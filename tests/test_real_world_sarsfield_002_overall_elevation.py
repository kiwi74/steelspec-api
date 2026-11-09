"""MILESTONE 24 — SARSFIELD FABS 002 REV 2 OVERALL-ELEVATION SOURCE-REFERENCE VIEW.

These tests pin the smallest seam between the source-supported overall-elevation view and
the existing fabrication-package coverage workflow:

    FABS 002 Rev 2 page 2 printed values
      -> AssemblyViewArtifact
      -> build_fabrication_package(views=..., required_views=("OVERALL ELEVATION",))
      -> package coverage (the view is COVERED)
      -> project gate (still BLOCKED while A-A/PL062 remain missing)

No PL062 geometry, hole coordinates, plate orientation, attachment detail or 2306-vs-2296
reconciliation is invented here.
"""
from __future__ import annotations

import dataclasses
import hashlib
import os
from io import BytesIO
from pathlib import Path

os.environ.setdefault(
    "SUPABASE_URL", "https://sarsfield-002-overall.test.supabase.co")
os.environ.setdefault(
    "SUPABASE_SERVICE_ROLE_KEY", "sarsfield-002-overall-placeholder-not-a-credential")

import pytest  # noqa: E402
from pypdf import PdfReader  # noqa: E402

from app.accuracy.sarsfield_002_inventory import (  # noqa: E402
    SARSFIELD_002_INVENTORY,
    SARSFIELD_002_REV_2_ISSUE,
    SOURCE_DOCUMENT_SHA256,
)
from app.cad_engine import fabrication_package as fp  # noqa: E402
from app.cad_engine.fabrication_package import build_fabrication_package  # noqa: E402
from app.cad_engine.package_coverage import (  # noqa: E402
    COVERED,
    MISSING,
    evaluate_package_coverage,
)
from app.cad_engine.project_coverage import (  # noqa: E402
    UNVERIFIED,
    ProjectCoverageEvidence,
    ProjectPackageEvidence,
    evaluate_project_coverage,
)
from app.cad_engine.project_fabricator_acceptance import (  # noqa: E402
    BLOCKED_MISSING_DELIVERABLES,
    evaluate_project_fabricator_acceptance,
)
from app.drawing_generator.sarsfield_002_assembly_views import (  # noqa: E402
    OVERALL_DRAWING_NUMBER,
    PARENT_ASSEMBLY,
    SARSFIELD_002_OVERALL_SOURCE,
    Sarsfield002OverallElevationSource,
    build_overall_elevation_view,
    build_sarsfield_002_views,
)
from tests.test_real_world_milestone16_project_coverage import (  # noqa: E402
    _sarsfield_inventory,
    _sarsfield_source_set,
)
from tests.test_real_world_sarsfield_002_package import _build as _build_sarsfield  # noqa: E402


def _text(pdf_bytes: bytes) -> str:
    reader = PdfReader(BytesIO(pdf_bytes))
    return " ".join(
        "\n".join(page.extract_text() or "" for page in reader.pages).split())


@pytest.fixture(scope="module")
def view():
    return build_overall_elevation_view()


@pytest.fixture(scope="module")
def built(tmp_path_factory):
    return _build_sarsfield(
        tmp_path_factory.mktemp("sarsfield-002-overall"),
        source_issue=SARSFIELD_002_REV_2_ISSUE,
    )


@pytest.fixture(scope="module")
def package(built, tmp_path_factory):
    return build_fabrication_package(
        built.acceptance,
        output_dir=tmp_path_factory.mktemp("sarsfield-002-overall-package"),
        views=build_sarsfield_002_views(),
        required_views=("OVERALL ELEVATION",),
    )


# ======================================================================================
# 1. Source identity, revision and provenance.
# ======================================================================================
def test_the_source_identity_and_revision_are_preserved(view):
    assert view.drawing_number == OVERALL_DRAWING_NUMBER
    assert view.parent_assembly == PARENT_ASSEMBLY
    assert view.source_view == "OVERALL ELEVATION"
    assert view.source_document_sha256 == SOURCE_DOCUMENT_SHA256
    assert "drawing 002 rev 2, page 2" in view.source_citation

    text = _text(view.pdf_bytes)
    assert "SARSFIELD FABS DRAWING 002 REV 2" in text
    assert "PAGE 2" in text
    assert SOURCE_DOCUMENT_SHA256 in text
    assert PARENT_ASSEMBLY in text
    assert "STEELSPEC" in text
    assert "FABRICATION DRAWING" in text

    record = fp._evaluate_view(view)
    assert record.status == fp.PACKAGE_VIEW_STATUS_VERIFIED


# ======================================================================================
# 2. The displayed source values and chains.
# ======================================================================================
def test_the_source_dimensions_and_chains_are_displayed(view):
    text = _text(view.pdf_bytes)
    for needle in (
        "2306 O/ALL",
        "89X6.0SHS x 2286 LENGTH",
        "100 | 200 | 1986",
        "0 | 100 | 300 | 2286",
        "T/FLG HLS",
        "2286",
        "2306",
    ):
        assert needle in text, needle

    source = SARSFIELD_002_OVERALL_SOURCE
    assert sum(source.upper_chain_mm) == source.member_length_mm
    assert source.lower_chain_mm[-1] == source.member_length_mm
    assert source.overall_mm == 2306


# ======================================================================================
# 3. Missing or invalid source values are rejected, never converted.
# ======================================================================================
@pytest.mark.parametrize("changes", [
    {"overall_mm": 0},
    {"overall_mm": 2296},
    {"overall_mm": None},
    {"overall_mm": 2306.0},
    {"overall_mm": True},
    {"member_length_mm": 0},
    {"member_length_mm": None},
    {"member_length_mm": 2286.0},
    {"page_number": 3},
    {"page_number": 2.0},
    {"upper_chain_mm": (100, 200)},
    {"upper_chain_mm": (100.0, 200, 1986)},
    {"lower_chain_mm": (0.0, 100, 300, 2286)},
    {"top_flange_note": ""},
    {"top_flange_note": None},
    {"drawing_number": "001"},
    {"revision": "A"},
    {"member_section": "89x5.0SHS"},
    {"source_document_sha256": "0" * 64},
    {"source_citation": ""},
    {"parent_assembly": "SELBY-005"},
    {"unresolved": ()},
    {"unresolved": ("2306 VS 2296 NOT RECONCILED.",)},
])
def test_missing_or_invalid_source_values_are_rejected(changes):
    with pytest.raises(ValueError):
        dataclasses.replace(SARSFIELD_002_OVERALL_SOURCE, **changes)


def test_a_non_source_object_is_never_converted():
    with pytest.raises(TypeError):
        build_overall_elevation_view(source={"overall_mm": 2306})


# ======================================================================================
# 4. No PL062 geometry and no reconciliation of the 2306-vs-2296 conflict.
# ======================================================================================
def test_no_pl062_geometry_or_resolved_discrepancy_is_invented(view):
    text = _text(view.pdf_bytes)
    for forbidden in ("90X10FL", "1 X 26", "1 x 26", "PL062 10", "PL062 GEOMETRY DRAWN"):
        assert forbidden not in text, forbidden
    for required in (
        "PL062 GEOMETRY NOT DRAWN",
        "A-A/PL062",
        "2306 VS 2296",
        "NOT RECONCILED",
        "NOT FABRICATION READY",
    ):
        assert required in text, required
    # The source spec itself exposes no plate/hole/attachment geometry to draw.
    fields = {field.name for field in dataclasses.fields(
        Sarsfield002OverallElevationSource)}
    assert not fields & {"plate", "holes", "hole_centres", "attachment", "orientation"}


# ======================================================================================
# 5. Package inclusion and coverage recognition.
# ======================================================================================
def test_the_view_is_packaged_and_the_requirement_is_covered(package):
    assert package.status == "READY"
    assert len(package.views) == 1
    record = package.views[0]
    assert record.drawing_number == OVERALL_DRAWING_NUMBER
    assert record.source_view == "OVERALL ELEVATION"
    assert record.status == fp.PACKAGE_VIEW_STATUS_VERIFIED

    artifact_path = (
        Path(package.manifest_path).parent / "drawings" / f"{OVERALL_DRAWING_NUMBER}.pdf")
    assert artifact_path.is_file()
    assert hashlib.sha256(artifact_path.read_bytes()).hexdigest() \
        == record.artifact_sha256

    coverage = evaluate_package_coverage(package, SARSFIELD_002_INVENTORY)
    assert coverage.by_requirement("sarsfield.view.overall-elevation").status == COVERED
    assert coverage.supplemental_views_evaluated is True
    assert coverage.supplemental_views_covered is True
    for requirement_id in (
        "sarsfield.connection.view-a-a",
        "sarsfield.part.pl062",
        "sarsfield.material-row.pl062",
    ):
        assert coverage.by_requirement(requirement_id).status == MISSING, requirement_id
    assert coverage.status == MISSING
    assert coverage.fully_covered is False


def test_without_the_view_the_requirement_remains_missing(built, tmp_path):
    package = build_fabrication_package(built.acceptance, output_dir=tmp_path)
    coverage = evaluate_package_coverage(package, SARSFIELD_002_INVENTORY)
    assert coverage.by_requirement("sarsfield.view.overall-elevation").status == MISSING


# ======================================================================================
# 6. The whole-project gate remains blocked.
# ======================================================================================
def test_the_project_gate_remains_blocked(package):
    coverage = evaluate_project_coverage(
        _sarsfield_source_set(confirmed=True),
        _sarsfield_inventory(),
        ProjectCoverageEvidence(packages=(
            ProjectPackageEvidence("sarsfield-002", package),)),
    )
    by_id = {item.requirement_id: item for item in coverage.results}
    # The artifact is present and package-covered, but the project-level result stays
    # UNVERIFIED because the scope's source-issue applicability is not established.
    assert by_id["sarsfield.view.overall-elevation"].status == UNVERIFIED
    assert "source issue is UNVERIFIED" in by_id[
        "sarsfield.view.overall-elevation"].detail

    missing = {
        item.requirement_id for item in coverage.results if item.status == MISSING}
    assert missing == {
        "sarsfield.connection.view-a-a",
        "sarsfield.part.pl062",
        "sarsfield.material-row.pl062",
    }

    result = evaluate_project_fabricator_acceptance(coverage)
    assert result.decision == BLOCKED_MISSING_DELIVERABLES
    assert result.review_eligible is False
    assert result.missing_required_count == 3
    blocker_ids = {
        blocker.requirement_id for blocker in result.blockers
        if blocker.code == BLOCKED_MISSING_DELIVERABLES
    }
    assert blocker_ids == missing
    # Scoped package readiness is not whole-project fabrication readiness.
    assert package.status == "READY"


def test_the_view_is_deterministic():
    first = build_overall_elevation_view()
    second = build_overall_elevation_view()
    assert first.pdf_bytes == second.pdf_bytes
