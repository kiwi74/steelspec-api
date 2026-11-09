"""M11 — MEMBER GEOMETRY, SPATIAL AND ASSEMBLY RECONSTRUCTION.

Focused tests over the real admitted Sarsfield evidence and synthetic full-evidence
fixtures. No database, Storage, network, secret or prohibited fabrication-side document is
used.
"""
from __future__ import annotations

import dataclasses
import datetime
import hashlib
import json
import os
from pathlib import Path

os.environ.setdefault("SUPABASE_URL", "https://m11-reconstruction.test.supabase.co")
os.environ.setdefault(
    "SUPABASE_SERVICE_ROLE_KEY", "m11-reconstruction-placeholder-not-a-credential")

import pytest  # noqa: E402
from pypdf import PdfReader  # noqa: E402

from app.cad_engine.a006_member_location_evidence import (  # noqa: E402
    load_location_evidence,
)
from app.cad_engine.a006_source_registry import (  # noqa: E402
    FABRICATION_COMPARISON_SOURCE_ID,
    STRUCTURAL_DESIGN_SOURCE_ID,
)
from app.cad_engine.drawing_production_engine import (  # noqa: E402
    generate_drawing_package,
)
from app.cad_engine.member_geometry_evidence import (  # noqa: E402
    FIELD_END,
    FIELD_GRID_REFERENCE,
    FIELD_LENGTH,
    FIELD_LEVEL,
    FIELD_ORIENTATION,
    FIELD_QUANTITY,
    FIELD_SECTION,
    FIELD_START,
    load_geometry_observations,
)
from app.cad_engine.member_geometry_reconstruction import (  # noqa: E402
    ASSEMBLY_BLOCKED,
    ASSEMBLY_NOT_ESTABLISHED,
    ASSEMBLY_READY_FOR_REVIEW,
    CLASS_DERIVED,
    CLASS_FACT,
    DIMENSION_STATUS_AMBIGUOUS,
    DIMENSION_STATUS_COMPLETE,
    DIMENSION_STATUS_CONFLICTED,
    DIMENSION_STATUS_INCOMPLETE,
    DIMENSION_STATUS_UNSUPPORTED,
    QA_DIMENSION_INCOMPLETE,
    QA_MEMBER_ENDPOINT,
    QA_MEMBER_LENGTH,
    QA_MEMBER_ORIENTATION,
    QA_MEMBER_QUANTITY,
    QA_RELATIONSHIP_UNRESOLVED,
    DimensionChainRequest,
    DimensionSegment,
    MemberPlacementEvidence,
    ProjectSpatialModel,
    ReconstructionRefused,
    apply_assembly_candidates,
    apply_member_reconstruction,
    build_project_spatial_model,
    evaluate_dimension_chain,
    recover_member_geometry,
    reconstruct_relationships_and_assemblies,
    write_reconstruction_report,
)
from tests.test_real_world_m7_design_fabrication_package import _build, _store
from tests.test_real_world_m8_package_model_integration import _build_real
from tests.test_real_world_m9_drawing_production import (
    _placements,
    _synthetic_member_package,
)

DATE = datetime.date(2026, 11, 6)
CAPTURES = Path(__file__).resolve().parents[1] / "artifacts" / "a006-design-source-captures"


def _pdf_text(path: Path) -> str:
    return " ".join(
        page.extract_text() or "" for page in PdfReader(str(path)).pages)


def _segment(
    segment_id, start, end, value, unit="mm", *,
    source_id=STRUCTURAL_DESIGN_SOURCE_ID,
    citation="38958_60 Sarsfield Structural drawings.pdf S101 page 4 rev F",
):
    return DimensionSegment(
        segment_id=segment_id, start_reference=start,
        end_reference=end, value=value, unit=unit,
        source_id=source_id, citation=citation)


def _chain(*segments, member_id=None, start="A", end="Z", chain_id="CHAIN-1"):
    return DimensionChainRequest(
        chain_id=chain_id, member_id=member_id, axis="X",
        start_reference=start, end_reference=end,
        segments=tuple(segments))


@pytest.fixture(scope="module")
def real_package():
    return _build_real()


@pytest.fixture(scope="module")
def real_recovery(real_package):
    observations = load_geometry_observations(
        CAPTURES / "a006-design-member-geometry-evidence.json")
    spatial = build_project_spatial_model(
        recover_member_geometry(real_package),
        geometry_observations=observations)
    recovery = recover_member_geometry(real_package)
    relationships = reconstruct_relationships_and_assemblies(
        real_package, recovery,
        location_evidence=load_location_evidence(
            CAPTURES / "a006-design-member-location-evidence.json"),
        spatial_model=spatial)
    return recovery, spatial, relationships


# ======================================================================================
# 1. Dimension-chain engine
# ======================================================================================
def test_dimension_chain_complete_multi_segment_is_derived():
    result = evaluate_dimension_chain(_chain(
        _segment("S1", "A", "B", 1000, "mm"),
        _segment("S2", "B", "C", 2, "m"),
        _segment("S3", "C", "Z", 50, "cm"),
    ))
    assert result.status == DIMENSION_STATUS_COMPLETE
    assert result.total_mm == 3500.0
    assert result.classification == CLASS_DERIVED
    assert len(result.steps) == 3
    assert result.steps[0].calculation
    assert all(step.citation for step in result.steps)
    assert "3500" in result.statement


def test_single_segment_chain_is_fact():
    result = evaluate_dimension_chain(_chain(
        _segment("S1", "A", "Z", 4000, "mm")))
    assert result.status == DIMENSION_STATUS_COMPLETE
    assert result.total_mm == 4000.0
    assert result.classification == CLASS_FACT


def test_incomplete_chain_returns_no_length():
    result = evaluate_dimension_chain(_chain(
        _segment("S1", "A", "B", 1000), start="A", end="Z"))
    assert result.status == DIMENSION_STATUS_INCOMPLETE
    assert result.total_mm is None
    assert result.missing


def test_conflicting_chain_returns_no_length():
    result = evaluate_dimension_chain(_chain(
        _segment("S1", "A", "B", 1000),
        _segment("S2", "A", "B", 1200)))
    assert result.status == DIMENSION_STATUS_CONFLICTED
    assert result.total_mm is None
    assert result.conflicts


def test_ambiguous_chain_with_two_paths_returns_no_length():
    result = evaluate_dimension_chain(_chain(
        _segment("S1", "A", "B", 1000),
        _segment("S2", "B", "Z", 2000),
        _segment("S3", "A", "C", 1000),
        _segment("S4", "C", "Z", 2000)))
    assert result.status == DIMENSION_STATUS_AMBIGUOUS
    assert result.total_mm is None
    assert result.ambiguous


def test_duplicate_segment_is_refused_as_double_count():
    result = evaluate_dimension_chain(_chain(
        _segment("S1", "A", "B", 1000),
        _segment("S1", "B", "Z", 2000)))
    assert result.status == DIMENSION_STATUS_AMBIGUOUS
    assert result.total_mm is None
    assert result.duplicates


def test_unsupported_unit_is_refused():
    result = evaluate_dimension_chain(_chain(
        _segment("S1", "A", "Z", 10, "ft")))
    assert result.status == DIMENSION_STATUS_UNSUPPORTED
    assert result.total_mm is None
    assert result.unsupported


def test_prohibited_source_role_is_refused_before_reading_the_value():
    with pytest.raises(ReconstructionRefused):
        evaluate_dimension_chain(_chain(
            _segment(
                "S1", "A", "Z", 1000,
                source_id=FABRICATION_COMPARISON_SOURCE_ID)))


# ======================================================================================
# 2. Real member recovery and spatial model
# ======================================================================================
def test_real_member_recovery_reports_no_claim_of_missing_geometry(real_recovery):
    recovery, _, _ = real_recovery
    assert recovery.member_count == 14
    assert recovery.length_stated_count == 0
    assert recovery.quantity_stated_count == 0
    assert recovery.position_stated_count == 0
    assert recovery.orientation_stated_count == 0
    assert recovery.drawing_eligible_count == 0
    codes = {item.code for item in recovery.qa}
    assert QA_MEMBER_LENGTH in codes
    assert QA_MEMBER_QUANTITY in codes
    assert QA_MEMBER_ENDPOINT in codes
    assert QA_MEMBER_ORIENTATION in codes
    assert all(
        item.field(FIELD_LENGTH).value is None
        for item in recovery.members)


def test_real_spatial_model_has_grid_chain_and_levels_but_no_placements(real_recovery):
    _, spatial, _ = real_recovery
    assert len(spatial.grid_chains) == 1
    chain = spatial.grid_chains[0]
    assert chain.total_mm == 25950.0
    assert chain.complete is True
    assert chain.classification == CLASS_FACT
    assert "never a member length" in chain.statement
    assert len(spatial.levels) == 2
    assert {item.elevation_mm for item in spatial.levels} == {22750.0, 22900.0}
    assert spatial.complete_placement_count == 0
    assert len(spatial.placements) == 14


def test_real_relationships_and_design_grouping(real_recovery):
    _, _, result = real_recovery
    assert len(result.relationships) == 5
    assert result.established_relationship_count == 2
    assert result.unresolved_relationship_count == 3
    pairs = {
        frozenset(item.source_marks) for item in result.relationships}
    assert frozenset(("B16", "B15")) in pairs
    assert frozenset(("B16", "B17")) in pairs
    connection_relationship = next(
        item for item in result.relationships if item.connection_id)
    assert connection_relationship.connection_id == "SS-CX-0020"
    assert connection_relationship.member_ids
    assert len(result.design_groupings) == 1
    grouping = result.design_groupings[0]
    assert set(grouping.source_marks) == {"B15", "B16", "B17"}
    assert grouping.source_detail == "38/S101"
    assert grouping.status == "DESIGN_GROUPING"
    assert "not a fabrication assembly" in grouping.statement
    assert result.assembly_candidates == ()
    assert result.fabrication_assembly_status == ASSEMBLY_NOT_ESTABLISHED
    assert QA_RELATIONSHIP_UNRESOLVED in {
        item.code for item in result.qa}


# ======================================================================================
# 3. Synthetic member geometry and M9 member drawing integration
# ======================================================================================
def _complete_member_package():
    package = _synthetic_member_package()
    members = []
    for index, member in enumerate(package.members):
        members.append(dataclasses.replace(
            member,
            start=(0.0, 0.0, 0.0) if index == 0 else (5000.0, 0.0, 0.0),
            end=(4000.0, 0.0, 0.0) if index == 0 else (9000.0, 0.0, 0.0),
            level=0.0,
            orientation="HORIZONTAL",
            field_classifications={
                **member.field_classifications,
                FIELD_START: CLASS_FACT,
                FIELD_END: CLASS_FACT,
                FIELD_LEVEL: CLASS_FACT,
                FIELD_ORIENTATION: CLASS_FACT,
            },
            missing_fields=(),
        ))
    return dataclasses.replace(package, members=tuple(members))


def test_synthetic_member_recovery_is_complete_and_feeds_m9(tmp_path):
    package = _complete_member_package()
    recovery = recover_member_geometry(package)
    assert recovery.drawing_eligible_count == 2
    updated = apply_member_reconstruction(package, recovery)
    result = generate_drawing_package(
        updated, tmp_path, issue_date=DATE, placements=_placements())
    assert result.rendered_member_count == 2
    artifact = next(
        item for item in result.artifacts if item.drawing_class == "MEMBER")
    text = _pdf_text(tmp_path / artifact.path)
    assert "4000" in text
    assert "200PFC" in text
    assert "300PLUS" in text
    assert "NOT FOR FABRICATION" in text


def test_derived_member_length_from_complete_chain_feeds_m9(tmp_path):
    package = _synthetic_member_package()
    members = list(package.members)
    first = dataclasses.replace(
        members[0],
        length_mm=None,
        field_classifications={
            **members[0].field_classifications,
            FIELD_LENGTH: "NOT_ESTABLISHED",
        },
        missing_fields=tuple(sorted(set(
            members[0].missing_fields + ("length",)))),
        part_drawing_status="BLOCKED",
    )
    members[0] = first
    package = dataclasses.replace(package, members=tuple(members))
    chain = _chain(
        _segment("S1", "A", "B", 1000, "mm"),
        _segment("S2", "B", "Z", 3, "m"),
        member_id=first.member_id)
    recovery = recover_member_geometry(
        package, dimension_chain_requests=[chain])
    field = next(
        item for item in recovery.members
        if item.member_id == first.member_id).field(FIELD_LENGTH)
    assert field.stated is True
    assert field.value == 4000.0
    assert field.classification == CLASS_DERIVED
    updated = apply_member_reconstruction(package, recovery)
    result = generate_drawing_package(
        updated, tmp_path, issue_date=DATE, placements=_placements())
    assert any(
        item.subject_id == first.member_id for item in result.artifacts)


def test_incomplete_chain_does_not_apply_a_length():
    package = _synthetic_member_package()
    members = list(package.members)
    first = dataclasses.replace(
        members[0], length_mm=None,
        field_classifications={
            **members[0].field_classifications,
            FIELD_LENGTH: "NOT_ESTABLISHED"},
        missing_fields=tuple(sorted(set(
            members[0].missing_fields + ("length",)))),
        part_drawing_status="BLOCKED")
    members[0] = first
    package = dataclasses.replace(package, members=tuple(members))
    recovery = recover_member_geometry(
        package,
        dimension_chain_requests=[_chain(
            _segment("S1", "A", "B", 1000),
            member_id=first.member_id, start="A", end="Z")])
    updated = apply_member_reconstruction(package, recovery)
    member = next(item for item in updated.members
                  if item.member_id == first.member_id)
    assert member.length_mm is None
    assert member.part_drawing_status == "BLOCKED"
    assert QA_DIMENSION_INCOMPLETE in {item.code for item in recovery.qa}


# ======================================================================================
# 4. Assembly reconstruction and M9 assembly integration
# ======================================================================================
def _complete_spatial_model(package):
    placements = tuple(
        MemberPlacementEvidence(
            member_id=member.member_id,
            source_mark=member.source_mark,
            start=(0.0, 0.0, 0.0),
            end=(4000.0, 0.0, 0.0),
            grid_reference="A/1",
            level=0.0,
            orientation="HORIZONTAL",
            status="MEMBER_PLACEMENT_COMPLETE",
            statement="SYNTHETIC explicit placement.")
        for member in package.members)
    return ProjectSpatialModel(
        package_id=package.identity.package_id,
        grid_chains=(), levels=(), placements=placements, qa=())


def test_assembly_candidate_and_m9_assembly_drawing(tmp_path):
    package = _complete_member_package()
    recovery = recover_member_geometry(package)
    spatial = _complete_spatial_model(package)
    result = reconstruct_relationships_and_assemblies(
        package, recovery, spatial_model=spatial)
    assert result.assembly_candidates
    candidate = result.assembly_candidates[0]
    assert candidate.status == ASSEMBLY_READY_FOR_REVIEW
    with_candidates = apply_assembly_candidates(package, result)
    drawing = generate_drawing_package(
        with_candidates, tmp_path, issue_date=DATE, placements=_placements())
    assert drawing.rendered_assembly_count == 1
    artifact = next(
        item for item in drawing.artifacts
        if item.drawing_class == "ASSEMBLY")
    text = _pdf_text(tmp_path / artifact.path)
    assert "ASSEMBLY PLAN" in text
    assert "B6" in text and "B7" in text
    assert "NOT FOR FABRICATION" in text


def test_assembly_candidate_blocked_without_placement():
    package = _complete_member_package()
    recovery = recover_member_geometry(package)
    result = reconstruct_relationships_and_assemblies(package, recovery)
    assert result.assembly_candidates
    assert result.assembly_candidates[0].status == "ASSEMBLY_CANDIDATE"
    assert result.assembly_candidates[0].blockers
    assert result.fabrication_assembly_status == "ASSEMBLY_CANDIDATE"


def test_design_grouping_is_never_promoted_to_a_fabrication_assembly(real_recovery):
    _, _, result = real_recovery
    assert result.design_groupings
    assert all(
        item.status == "DESIGN_GROUPING" for item in result.design_groupings)
    # A design grouping alone creates no assembly candidate.
    assert result.assembly_candidates == ()
    assert all(
        item.membership_basis != "DESIGN_GROUPING"
        for item in result.assembly_candidates)


# ======================================================================================
# 5. QA, identity, report and prohibited sources
# ======================================================================================
def test_relationship_and_assembly_identities_are_deterministic(real_recovery):
    _, _, first = real_recovery
    _, _, second = real_recovery
    assert [item.relationship_id for item in first.relationships] == [
        item.relationship_id for item in second.relationships]
    assert [item.grouping_id for item in first.design_groupings] == [
        item.grouping_id for item in second.design_groupings]
    for item in first.relationships:
        assert item.relationship_id.startswith("SS-REL-")
        assert "A006" not in item.relationship_id
        assert "FAB" not in item.relationship_id


def test_reconstruction_report_is_complete(real_recovery, tmp_path):
    recovery, spatial, relationships = real_recovery
    manifest_path = write_reconstruction_report(
        tmp_path, recovery, spatial, relationships)
    manifest = json.loads(manifest_path.read_text())
    assert manifest["schema"] == "steelspec-member-reconstruction-manifest-1"
    assert manifest["member_count"] == 14
    assert manifest["length_stated_count"] == 0
    assert manifest["explicit_length_count"] == 0
    assert manifest["derived_length_count"] == 0
    assert manifest["complete_dimension_chain_count"] == 0
    assert manifest["grid_chain_count"] == 1
    assert manifest["level_count"] == 2
    assert manifest["complete_placement_count"] == 0
    assert manifest["relationship_count"] == 5
    assert manifest["design_grouping_count"] == 1
    assert manifest["assembly_candidate_count"] == 0
    assert manifest["readiness"]["fabrication_ready"] is False
    for item in manifest["files"]:
        path = tmp_path / item["path"]
        assert path.exists()
        if item["sha256"] is not None:
            assert hashlib.sha256(path.read_bytes()).hexdigest() == item["sha256"]
    for name in (
            "member-geometry-reconstruction.json",
            "project-spatial-model.json",
            "relationship-assembly-reconstruction.json",
            "member-geometry-qa.json"):
        assert (tmp_path / name).exists()


def test_prohibited_source_role_is_refused_in_member_dimension_chain():
    with pytest.raises(ReconstructionRefused):
        recover_member_geometry(
            _synthetic_member_package(),
            dimension_chain_requests=[_chain(
                _segment(
                    "S1", "A", "Z", 4000,
                    source_id=FABRICATION_COMPARISON_SOURCE_ID))])
