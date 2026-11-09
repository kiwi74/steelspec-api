"""MILESTONE 16 (Stage 3) — PROJECT COVERAGE EVALUATOR.

Coverage is evaluated only from explicitly supplied package evidence and explicit
requirement/artifact links. No discovery, fuzzy matching, revision selection or project
COMPLETE claim exists.
"""
from __future__ import annotations

import dataclasses
import json
import os
from pathlib import Path

os.environ.setdefault("SUPABASE_URL", "https://m16-coverage.test.supabase.co")
os.environ.setdefault(
    "SUPABASE_SERVICE_ROLE_KEY", "m16-coverage-placeholder-not-a-credential")

import pytest  # noqa: E402

from app.accuracy.sarsfield_002_inventory import (  # noqa: E402
    SARSFIELD_002_INVENTORY,
    SARSFIELD_002_REV_2_ISSUE,
    SARSFIELD_002_SOURCE_ISSUE_NOTE,
)
from app.accuracy.selby_sheet_005 import (  # noqa: E402
    SOURCE_DOCUMENT_SHA256,
    SOURCE_DRAWING_NUMBER,
    SOURCE_PAGE_NUMBER,
    SOURCE_REVISION,
)
from app.accuracy.selby_sheet_005_inventory import (  # noqa: E402
    SELBY_SHEET_005_INVENTORY,
    SELBY_SHEET_005_ISSUES,
    SELBY_SHEET_005_REV_A_ISSUE,
    SELBY_SHEET_005_SOURCE_ISSUE_NOTE,
)
from app.cad_engine.package_coverage import (  # noqa: E402
    DISPOSITION_OUT_OF_SCOPE,
    DISPOSITION_REQUIRED,
    DISPOSITION_UNRESOLVED,
)
from app.cad_engine.project_coverage import (  # noqa: E402
    COVERED,
    MISSING,
    OUT_OF_SCOPE,
    UNRESOLVED,
    UNVERIFIED,
    ArtifactEvidenceLink,
    ProjectCoverageEvidence,
    ProjectPackageEvidence,
    evaluate_project_coverage,
)
from app.cad_engine.project_deliverable_inventory import (  # noqa: E402
    KIND_ASSEMBLY_MEMBER,
    KIND_MATERIAL_LIST_ROW,
    KIND_PART_SHEET,
    ProjectDeliverableInventory,
    ProjectDeliverableRequirement,
    ScopedDeliverableInventory,
    assembly_member_requirements_from_rows,
    material_list_requirements_from_rows,
)
from app.cad_engine.project_source_set import (  # noqa: E402
    APPLICABILITY_CONFIRMED,
    DISCOVERY_READ,
    DiscoveredSourceDocument,
    ProjectSourceSet,
    SourcePageIdentity,
)
from tests.test_real_world_sarsfield_002_package import _build as _build_sarsfield  # noqa: E402
from tests.test_real_world_selby_sheet_005_complete import _build as _build_selby  # noqa: E402

REPO = Path(__file__).resolve().parents[1]
DATA = REPO / "tests" / "data"
A006_MANIFEST = REPO / "artifacts" / "a006-production-package" / "pilot-manifest.json"

SELBY_CAPTURE_FILES = (
    "selby_square_page_extractions.json",
    "selby_square_pages_6_10_extractions.json",
    "selby_square_pages_11_15_extractions.json",
    "selby_square_pages_16_20_extractions.json",
    "selby_square_pages_21_25_extractions.json",
    "selby_square_pages_26_30_extractions.json",
    "selby_square_pages_31_32_extractions.json",
)

SARSFIELD_SHA256 = (
    "cd301684f04c6f4b67d90c0571006e9759d4393f6eda65ec131bf3953b5beb7a")


def _load(name: str) -> list[dict]:
    return json.loads((DATA / name).read_text())


def _selby_pages(document_id: str = "selby-fabs",
                  content_sha256: str | None = SOURCE_DOCUMENT_SHA256):
    captures: list[dict] = []
    for name in SELBY_CAPTURE_FILES:
        captures.extend(_load(name))
    return tuple(
        SourcePageIdentity.from_capture(
            capture, document_id=document_id, content_sha256=content_sha256)
        for capture in captures
    )


def _selby_source_set(*, confirmed: bool = True, conflict: bool = True) -> ProjectSourceSet:
    document = DiscoveredSourceDocument(
        document_id="selby-fabs",
        content_sha256=SOURCE_DOCUMENT_SHA256,
        source_format="PDF",
        file_name="FABs.pdf",
        page_count=32,
        discovery_state=DISCOVERY_READ,
        applicability_state=(
            APPLICABILITY_CONFIRMED if confirmed else "UNCONFIRMED"),
        applicability_evidence=(
            "TEST FIXTURE: applicability confirmed for coverage linkage"
            if confirmed else None),
        pages=_selby_pages(),
    )
    return ProjectSourceSet(
        project_id="fixture:selby",
        documents=(document,),
        source_issues=(
            SELBY_SHEET_005_ISSUES if conflict
            else (SELBY_SHEET_005_REV_A_ISSUE,)),
    )


def _sarsfield_source_set(*, confirmed: bool = True) -> ProjectSourceSet:
    captures = _load("sarsfield_fabs_page_extractions.json")
    pages = tuple(
        SourcePageIdentity.from_capture(
            capture, document_id="sarsfield-fabs", content_sha256=SARSFIELD_SHA256)
        for capture in captures)
    document = DiscoveredSourceDocument(
        document_id="sarsfield-fabs",
        content_sha256=SARSFIELD_SHA256,
        source_format="PDF",
        file_name="FABS.pdf",
        page_count=51,
        discovery_state=DISCOVERY_READ,
        applicability_state=(
            APPLICABILITY_CONFIRMED if confirmed else "UNCONFIRMED"),
        applicability_evidence=(
            "TEST FIXTURE: applicability confirmed for coverage linkage"
            if confirmed else None),
        pages=pages,
    )
    return ProjectSourceSet(
        project_id="fixture:sarsfield",
        documents=(document,),
        source_issues=(SARSFIELD_002_REV_2_ISSUE,),
    )


@pytest.fixture(scope="module")
def selby_package(tmp_path_factory):
    return _build_selby(tmp_path_factory.mktemp("m16-coverage-selby"))


@pytest.fixture(scope="module")
def sarsfield_package(tmp_path_factory):
    return _build_sarsfield(
        tmp_path_factory.mktemp("m16-coverage-sarsfield"),
        source_issue=SARSFIELD_002_REV_2_ISSUE,
    )


def _selby_inventory() -> ProjectDeliverableInventory:
    scope = ScopedDeliverableInventory(
        scope_id="selby-005",
        inventory=SELBY_SHEET_005_INVENTORY,
        source_document_id="selby-fabs",
        unresolved_conflicts=(SELBY_SHEET_005_SOURCE_ISSUE_NOTE,),
    )
    return ProjectDeliverableInventory(
        project_id="fixture:selby",
        scopes=(scope,),
        conflicts=(SELBY_SHEET_005_SOURCE_ISSUE_NOTE,),
    )


def _sarsfield_inventory() -> ProjectDeliverableInventory:
    scope = ScopedDeliverableInventory(
        scope_id="sarsfield-002",
        inventory=SARSFIELD_002_INVENTORY,
        source_document_id="sarsfield-fabs",
        unresolved_conflicts=(SARSFIELD_002_SOURCE_ISSUE_NOTE,),
    )
    return ProjectDeliverableInventory(
        project_id="fixture:sarsfield",
        scopes=(scope,),
    )


def _a006_inventory() -> ProjectDeliverableInventory:
    manifest = json.loads(A006_MANIFEST.read_text())
    rows = manifest["schedule_rows"]
    members = assembly_member_requirements_from_rows(
        rows, scope_id="a006", source_document_id="fixture:a006")
    material_rows = material_list_requirements_from_rows(
        rows, scope_id="a006", source_document_id="fixture:a006")
    return ProjectDeliverableInventory(
        project_id="fixture:a006",
        scopes=(),
        additional_requirements=members + material_rows,
        limitations=tuple(manifest.get("limitations") or ()),
        conflicts=("A006 pilot evidence is per-assembly, not project completeness",),
    )


def _pl008_requirement(requirement_id: str = "test.selby.pl008") -> ProjectDeliverableRequirement:
    return ProjectDeliverableRequirement(
        requirement_id=requirement_id,
        kind=KIND_PART_SHEET,
        identity="PL008",
        citation="SELBY-C1136 sheet 005 rev A, page 5, material-list row PL008",
        disposition=DISPOSITION_REQUIRED,
        source_document_sha256=SOURCE_DOCUMENT_SHA256,
        source_document_id="selby-fabs",
        drawing_number=SOURCE_DRAWING_NUMBER,
        revision=SOURCE_REVISION,
        source_page=SOURCE_PAGE_NUMBER,
    )


def _pl008_item(selby_package):
    return next(
        item for item in selby_package.package.items
        if item.artifact_kind == "SINGLE_PART" and item.piece_mark == "PL008")


def _pl008_link(item, requirement_id: str = "test.selby.pl008") -> ArtifactEvidenceLink:
    return ArtifactEvidenceLink(
        requirement_id=requirement_id,
        package_scope_id="selby-package",
        artifact_drawing_number=item.drawing_number,
        citation="explicit test evidence link",
        artifact_kind="SINGLE_PART",
        piece_mark="PL008",
        source_document_id="selby-fabs",
        source_document_sha256=SOURCE_DOCUMENT_SHA256,
        drawing_number=SOURCE_DRAWING_NUMBER,
        revision=SOURCE_REVISION,
        source_page=SOURCE_PAGE_NUMBER,
    )


def _positive_evidence(selby_package, link):
    return ProjectCoverageEvidence(
        packages=(ProjectPackageEvidence("selby-package", selby_package.package),),
        links=(link,),
    )


def _positive_inventory(requirement: ProjectDeliverableRequirement):
    return ProjectDeliverableInventory(
        project_id="fixture:selby",
        scopes=(),
        additional_requirements=(requirement,),
    )


# ======================================================================================
# 1. COVERED requires explicit linkage and complete known identity.
# ======================================================================================
def test_matching_requirement_with_explicit_link_is_covered(selby_package):
    requirement = _pl008_requirement()
    result = evaluate_project_coverage(
        _selby_source_set(confirmed=True, conflict=False),
        _positive_inventory(requirement),
        _positive_evidence(selby_package, _pl008_link(_pl008_item(selby_package))),
    )
    covered = result.results[0]
    assert covered.status == COVERED
    assert covered.matched_artifact_drawing_number == _pl008_item(selby_package).drawing_number
    assert covered.matched_piece_mark == "PL008"
    assert covered.source_document_sha256 == SOURCE_DOCUMENT_SHA256
    assert covered.drawing_number == SOURCE_DRAWING_NUMBER
    assert covered.revision == SOURCE_REVISION
    assert covered.source_page == SOURCE_PAGE_NUMBER


# ======================================================================================
# 2. Wrong identity fields cannot produce COVERED.
# ======================================================================================
@pytest.mark.parametrize("field,value", [
    ("source_document_sha256", "f" * 64),
    ("drawing_number", "006"),
    ("revision", "2"),
    ("source_document_id", "another-document"),
    ("source_page", 6),
])
def test_wrong_identity_cannot_be_covered(selby_package, field, value):
    requirement = _pl008_requirement()
    link = dataclasses.replace(
        _pl008_link(_pl008_item(selby_package)), **{field: value})
    result = evaluate_project_coverage(
        _selby_source_set(confirmed=True, conflict=False),
        _positive_inventory(requirement),
        _positive_evidence(selby_package, link),
    )
    assert result.results[0].status == UNVERIFIED


def test_missing_identity_is_unverified(selby_package):
    requirement = _pl008_requirement()
    link = dataclasses.replace(
        _pl008_link(_pl008_item(selby_package)),
        source_document_sha256=None)
    result = evaluate_project_coverage(
        _selby_source_set(confirmed=True, conflict=False),
        _positive_inventory(requirement),
        _positive_evidence(selby_package, link),
    )
    assert result.results[0].status == UNVERIFIED
    assert "source document hash" in result.results[0].detail


# ======================================================================================
# 3. Required with no evidence is MISSING.
# ======================================================================================
def test_required_without_evidence_is_missing():
    requirement = _pl008_requirement()
    result = evaluate_project_coverage(
        ProjectSourceSet(project_id="fixture:selby", documents=()),
        _positive_inventory(requirement),
    )
    assert result.results[0].status == MISSING


# ======================================================================================
# 4. UNRESOLVED and OUT_OF_SCOPE stay distinct.
# ======================================================================================
def test_unresolved_and_out_of_scope_are_not_covered():
    unresolved = dataclasses.replace(
        _pl008_requirement("test.unresolved"),
        disposition=DISPOSITION_UNRESOLVED,
        disposition_reason="the source does not establish this deliverable")
    out_of_scope = dataclasses.replace(
        _pl008_requirement("test.out-of-scope"),
        disposition=DISPOSITION_OUT_OF_SCOPE,
        disposition_reason="explicitly excluded")
    inventory = ProjectDeliverableInventory(
        project_id="fixture:selby",
        scopes=(),
        additional_requirements=(unresolved, out_of_scope),
    )
    result = evaluate_project_coverage(
        ProjectSourceSet(project_id="fixture:selby", documents=()),
        inventory,
    )
    by_id = {item.requirement_id: item for item in result.results}
    assert by_id["test.unresolved"].status == UNRESOLVED
    assert by_id["test.out-of-scope"].status == OUT_OF_SCOPE
    assert all(item.status != COVERED for item in result.results)


# ======================================================================================
# 5. Selby PL008 remains Rev A; PL041 cannot satisfy it; conflict survives.
# ======================================================================================
def test_selby_pl008_stays_rev_a_and_conflict_survives(selby_package):
    inventory = _selby_inventory()
    result = evaluate_project_coverage(
        _selby_source_set(confirmed=True, conflict=True),
        inventory,
        ProjectCoverageEvidence(
            packages=(ProjectPackageEvidence("selby-005", selby_package.package),)),
    )
    pl008 = next(item for item in result.results
                 if item.requirement_id == "selby.part.pl008")
    assert pl008.status == UNVERIFIED
    assert pl008.source_document_sha256 == SOURCE_DOCUMENT_SHA256
    assert pl008.drawing_number == "005"
    assert pl008.revision == "A"
    assert pl008.source_page == 5
    assert result.source_issue_conflicts
    assert result.source_issue_conflicts[0]["drawing_number"] == "005"
    assert not any(item.requirement_id == "selby.part.pl041"
                   for item in result.results)
    assert result.inventory_state == "PARTIAL"


# ======================================================================================
# 6. Sarsfield missing deliverables remain missing.
# ======================================================================================
def test_sarsfield_a_a_pl062_and_overall_remain_missing(sarsfield_package):
    inventory = _sarsfield_inventory()
    result = evaluate_project_coverage(
        _sarsfield_source_set(confirmed=True),
        inventory,
        ProjectCoverageEvidence(
            packages=(ProjectPackageEvidence("sarsfield-002", sarsfield_package.package),)),
    )
    by_id = {item.requirement_id: item for item in result.results}
    for requirement_id in (
        "sarsfield.connection.view-a-a",
        "sarsfield.part.pl062",
        "sarsfield.material-row.pl062",
        "sarsfield.view.overall-elevation",
    ):
        assert by_id[requirement_id].status == MISSING, requirement_id
    assert by_id["sarsfield.connection.view-b-b"].status == UNVERIFIED
    assert by_id["sarsfield.view.overall-elevation"].identity == "OVERALL ELEVATION"
    assert by_id["sarsfield.connection.view-b-b"].kind != \
        by_id["sarsfield.view.overall-elevation"].kind


# ======================================================================================
# 7. A006 unresolved assembly/material rows survive aggregation.
# ======================================================================================
def test_a006_pl032_and_material_rows_remain_unresolved():
    inventory = _a006_inventory()
    result = evaluate_project_coverage(
        ProjectSourceSet(project_id="fixture:a006", documents=()),
        inventory,
    )
    by_id = {item.requirement_id: item for item in result.results}
    pl032 = by_id["a006.assembly-member.PL032"]
    assert pl032.status == UNRESOLVED
    assert pl032.unresolved_conflicts
    assert "CONFLICTING_ASSEMBLY" in (pl032.detail or "")
    assert by_id["a006.assembly-member.054X"].status == MISSING
    for requirement_id in (
        "a006.material-row.054X",
        "a006.material-row.PL032",
        "a006.material-row.CL006",
    ):
        assert by_id[requirement_id].status == UNRESOLVED
        assert by_id[requirement_id].kind == KIND_MATERIAL_LIST_ROW
        assert by_id[requirement_id].status != COVERED
    assert by_id["a006.material-row.054X"].kind != KIND_PART_SHEET


# ======================================================================================
# 8. Duplicate/ambiguous evidence is rejected or explicitly unverified.
# ======================================================================================
def test_duplicate_requirement_ids_are_rejected():
    requirement = _pl008_requirement()
    with pytest.raises(ValueError, match="duplicate requirement_id"):
        ProjectDeliverableInventory(
            project_id="fixture:selby",
            scopes=(),
            additional_requirements=(requirement, requirement),
        )


def test_duplicate_evidence_is_rejected(selby_package):
    package_evidence = ProjectPackageEvidence("selby-package", selby_package.package)
    with pytest.raises(ValueError, match="duplicate package evidence"):
        ProjectCoverageEvidence(packages=(package_evidence, package_evidence))

    link = _pl008_link(_pl008_item(selby_package))
    with pytest.raises(ValueError, match="duplicate artifact evidence links"):
        ProjectCoverageEvidence(
            packages=(package_evidence,), links=(link, link))


def test_ambiguous_duplicate_artifact_is_unverified(selby_package):
    requirement = _pl008_requirement()
    link = _pl008_link(_pl008_item(selby_package))
    items = list(selby_package.package.items)
    index = next(i for i, item in enumerate(items)
                 if item.artifact_kind == "SINGLE_PART" and item.piece_mark == "PL008")
    items.append(dataclasses.replace(items[index], piece_mark="PL008-DUPLICATE"))
    broken = dataclasses.replace(selby_package.package, items=tuple(items))
    result = evaluate_project_coverage(
        _selby_source_set(confirmed=True, conflict=False),
        _positive_inventory(requirement),
        ProjectCoverageEvidence(
            packages=(ProjectPackageEvidence("selby-package", broken),),
            links=(link,),
        ),
    )
    assert result.results[0].status == UNVERIFIED
    assert "claim drawing number" in result.results[0].detail


# ======================================================================================
# 9. Determinism regardless of evidence ordering.
# ======================================================================================
def test_results_are_stable_regardless_of_input_order(selby_package):
    pl008 = _pl008_requirement("test.selby.pl008")
    part_005_item = next(
        item for item in selby_package.package.items
        if item.artifact_kind == "SINGLE_PART" and item.piece_mark == "005")
    part_005 = dataclasses.replace(
        _pl008_requirement("test.selby.005"),
        identity="005",
        citation="SELBY-C1136 sheet 005 rev A, page 5, material-list row 005",
    )
    link_005 = ArtifactEvidenceLink(
        requirement_id="test.selby.005",
        package_scope_id="selby-package",
        artifact_drawing_number=part_005_item.drawing_number,
        citation="explicit test evidence link",
        artifact_kind="SINGLE_PART",
        piece_mark="005",
        source_document_id="selby-fabs",
        source_document_sha256=SOURCE_DOCUMENT_SHA256,
        drawing_number=SOURCE_DRAWING_NUMBER,
        revision=SOURCE_REVISION,
        source_page=SOURCE_PAGE_NUMBER,
    )
    inventory_a = ProjectDeliverableInventory(
        project_id="fixture:selby", scopes=(),
        additional_requirements=(pl008, part_005))
    inventory_b = ProjectDeliverableInventory(
        project_id="fixture:selby", scopes=(),
        additional_requirements=(part_005, pl008))
    evidence_a = ProjectCoverageEvidence(
        packages=(ProjectPackageEvidence("selby-package", selby_package.package),),
        links=(_pl008_link(_pl008_item(selby_package)), link_005))
    evidence_b = ProjectCoverageEvidence(
        packages=(ProjectPackageEvidence("selby-package", selby_package.package),),
        links=(link_005, _pl008_link(_pl008_item(selby_package))))
    source_set = _selby_source_set(confirmed=True, conflict=False)
    assert evaluate_project_coverage(
        source_set, inventory_a, evidence_a).as_dict() == \
        evaluate_project_coverage(source_set, inventory_b, evidence_b).as_dict()


# ======================================================================================
# 10. Empty/partial projects never claim completeness.
# ======================================================================================
def test_empty_and_partial_projects_have_no_complete_state():
    empty = evaluate_project_coverage(
        ProjectSourceSet(project_id="empty", documents=()),
        ProjectDeliverableInventory(project_id="empty", scopes=()),
    )
    assert empty.results == ()
    assert empty.inventory_state == "EMPTY"
    assert empty.status_counts == {
        "COVERED": 0, "MISSING": 0, "UNVERIFIED": 0,
        "UNRESOLVED": 0, "OUT_OF_SCOPE": 0}
    assert not hasattr(empty, "complete")
    assert "COMPLETE" not in empty.status_counts

    partial = evaluate_project_coverage(
        ProjectSourceSet(project_id="fixture:a006", documents=()),
        _a006_inventory(),
    )
    assert partial.inventory_state == "PARTIAL"
    assert partial.status_counts[MISSING] > 0
    assert partial.status_counts[UNRESOLVED] > 0
    assert not hasattr(partial, "complete")


def test_source_document_must_be_confirmed_for_coverage(selby_package):
    requirement = _pl008_requirement()
    result = evaluate_project_coverage(
        _selby_source_set(confirmed=False, conflict=False),
        _positive_inventory(requirement),
        _positive_evidence(selby_package, _pl008_link(_pl008_item(selby_package))),
    )
    assert result.results[0].status == UNVERIFIED
    assert "CONFIRMED_APPLICABLE" in result.results[0].detail
