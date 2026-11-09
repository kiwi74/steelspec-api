"""MILESTONE 16 (Stage 2) — PROJECT DELIVERABLE INVENTORY.

The project inventory composes existing single-scope inventories and conservative
evidence-derived requirements. It does not evaluate coverage or claim project completeness.
"""
from __future__ import annotations

import dataclasses
import json
import os
from pathlib import Path

os.environ.setdefault("SUPABASE_URL", "https://m16-inventory.test.supabase.co")
os.environ.setdefault(
    "SUPABASE_SERVICE_ROLE_KEY", "m16-inventory-placeholder-not-a-credential")

import pytest  # noqa: E402

from app.accuracy.sarsfield_002_inventory import (  # noqa: E402
    SARSFIELD_002_INVENTORY,
    SARSFIELD_002_SOURCE_ISSUE_NOTE,
)
from app.accuracy.selby_sheet_005_inventory import (  # noqa: E402
    SELBY_SHEET_005_INVENTORY,
    SELBY_SHEET_005_SOURCE_ISSUE_NOTE,
)
from app.cad_engine.package_coverage import (  # noqa: E402
    DISPOSITION_REQUIRED,
    DISPOSITION_UNRESOLVED,
)
from app.cad_engine.project_deliverable_inventory import (  # noqa: E402
    KIND_ASSEMBLY_MEMBER,
    KIND_DRAWING_SHEET,
    KIND_MATERIAL_LIST_ROW,
    KIND_PART_SHEET,
    PROJECT_INVENTORY_EMPTY,
    PROJECT_INVENTORY_PARTIAL,
    PROJECT_INVENTORY_STATES,
    ProjectDeliverableInventory,
    ScopedDeliverableInventory,
    assembly_member_requirements_from_rows,
    drawing_sheet_requirements_from_pages,
    material_list_requirements_from_rows,
)
from app.cad_engine.project_source_set import (  # noqa: E402
    SourcePageIdentity,
)
from app.cad_engine.source_issue import SOURCE_ISSUE_UNVERIFIED  # noqa: E402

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


def _load(name: str) -> list[dict]:
    return json.loads((DATA / name).read_text())


def _selby_pages() -> tuple[SourcePageIdentity, ...]:
    captures: list[dict] = []
    for name in SELBY_CAPTURE_FILES:
        captures.extend(_load(name))
    return tuple(
        SourcePageIdentity.from_capture(
            capture, document_id="fixture:selby_square_fabs", content_sha256=None)
        for capture in captures
    )


def _selby_scope() -> ScopedDeliverableInventory:
    return ScopedDeliverableInventory(
        scope_id="selby-005",
        inventory=SELBY_SHEET_005_INVENTORY,
        source_document_id="fixture:selby_square_fabs",
        unresolved_conflicts=(SELBY_SHEET_005_SOURCE_ISSUE_NOTE,),
        limitations=("repository fixtures cover the 32-page FABs capture set only",),
    )


def _sarsfield_scope() -> ScopedDeliverableInventory:
    return ScopedDeliverableInventory(
        scope_id="sarsfield-002",
        inventory=SARSFIELD_002_INVENTORY,
        source_document_id="fixture:sarsfield_fabs",
        unresolved_conflicts=(SARSFIELD_002_SOURCE_ISSUE_NOTE,),
        limitations=("drawing 002 page 2 only; FITS/ISO/transmittal are not fixtures",),
    )


def _a006_requirements():
    manifest = json.loads(A006_MANIFEST.read_text())
    rows = manifest["schedule_rows"]
    members = assembly_member_requirements_from_rows(
        rows, scope_id="a006", source_document_id="fixture:a006")
    material_rows = material_list_requirements_from_rows(
        rows, scope_id="a006", source_document_id="fixture:a006")
    return manifest, members, material_rows


# ======================================================================================
# 1. Stable requirement IDs and deterministic output.
# ======================================================================================
def test_requirement_ids_and_output_are_stable():
    first = ProjectDeliverableInventory(
        project_id="fixture:selby-sarsfield",
        scopes=(_selby_scope(), _sarsfield_scope()),
        conflicts=(SELBY_SHEET_005_SOURCE_ISSUE_NOTE,),
    )
    second = ProjectDeliverableInventory(
        project_id="fixture:selby-sarsfield",
        scopes=(_selby_scope(), _sarsfield_scope()),
        conflicts=(SELBY_SHEET_005_SOURCE_ISSUE_NOTE,),
    )
    assert first.as_dict() == second.as_dict()
    assert [requirement.requirement_id for requirement in first.requirements] == [
        requirement.requirement_id for requirement in second.requirements]
    assert len(first.requirements_by_id) == len(first.requirements)


# ======================================================================================
# 2. Multiple documents and revisions coexist without being merged.
# ======================================================================================
def test_multiple_documents_and_revisions_coexist():
    inventory = ProjectDeliverableInventory(
        project_id="fixture:multi",
        scopes=(_selby_scope(), _sarsfield_scope()),
        conflicts=(SELBY_SHEET_005_SOURCE_ISSUE_NOTE,),
    )
    assert len(inventory.scopes) == 2
    selby = inventory.by_requirement("selby.connection.view-a-a")
    sarsfield = inventory.by_requirement("sarsfield.connection.view-b-b")
    assert selby is not None and sarsfield is not None
    assert (selby.drawing_number, selby.revision) == ("005", "A")
    assert (sarsfield.drawing_number, sarsfield.revision) == ("002", "2")
    assert selby.scope_id != sarsfield.scope_id
    assert selby.source_document_sha256 != sarsfield.source_document_sha256
    assert len({requirement.requirement_id for requirement in inventory.requirements}) \
        == len(inventory.requirements)


# ======================================================================================
# 3. Every imported single-scope requirement remains traceable.
# ======================================================================================
def test_imported_requirements_remain_traceable():
    inventory = ProjectDeliverableInventory(
        project_id="fixture:trace",
        scopes=(_selby_scope(), _sarsfield_scope()),
    )
    for source_inventory, scope_id in (
            (SELBY_SHEET_005_INVENTORY, "selby-005"),
            (SARSFIELD_002_INVENTORY, "sarsfield-002")):
        for source_requirement in source_inventory.requirements:
            imported = inventory.by_requirement(source_requirement.requirement_id)
            assert imported is not None
            assert imported.scope_id == scope_id
            assert imported.imported_from_inventory == source_inventory.inventory_id
            assert imported.source_document_sha256 == \
                source_inventory.source_document_sha256
            assert imported.source_issue == source_inventory.source_issue
            assert imported.drawing_number == source_requirement.drawing_number
            assert imported.revision == source_requirement.revision
            assert imported.source_page == source_requirement.source_page
            assert imported.citation == source_requirement.citation


# ======================================================================================
# 4. Missing and ambiguous source identities remain visible.
# ======================================================================================
def test_missing_and_ambiguous_drawing_identities_are_not_omitted():
    pages = _selby_pages()
    requirements = drawing_sheet_requirements_from_pages(
        pages, scope_id="selby-sheets", source_document_id="fixture:selby_square_fabs")
    assert len(requirements) == 32
    by_page = {requirement.source_page: requirement for requirement in requirements}
    assert by_page[6].identity == "006x"
    assert by_page[7].identity == "007X"
    assert by_page[22].identity == "C1136 022X"
    assert by_page[22].disposition == DISPOSITION_UNRESOLVED
    assert "ambiguous" in (by_page[22].disposition_reason or "").lower()
    assert all(requirement.kind == KIND_DRAWING_SHEET for requirement in requirements)

    structural_pages = tuple(
        SourcePageIdentity.from_capture(
            capture, document_id="fixture:sarsfield_structural", content_sha256=None)
        for capture in _load("sarsfield_structural_page_extractions.json"))
    structural = drawing_sheet_requirements_from_pages(
        structural_pages, scope_id="sarsfield-structural",
        source_document_id="fixture:sarsfield_structural")
    first = next(requirement for requirement in structural
                 if requirement.source_page == 1)
    assert first.disposition == DISPOSITION_UNRESOLVED
    assert "no drawing number" in (first.disposition_reason or "")
    assert "no revision" in (first.disposition_reason or "")
    assert first.drawing_number is None
    assert first.revision is None


# ======================================================================================
# 5. Source-issue conflicts survive composition.
# ======================================================================================
def test_source_issue_conflicts_survive_composition():
    inventory = ProjectDeliverableInventory(
        project_id="fixture:conflict",
        scopes=(_selby_scope(),),
        conflicts=(SELBY_SHEET_005_SOURCE_ISSUE_NOTE,),
    )
    scope = inventory.scopes[0]
    assert scope.inventory.resolved_source_issue_status == SOURCE_ISSUE_UNVERIFIED
    assert inventory.inventory_state == PROJECT_INVENTORY_PARTIAL
    assert any("PL041" in conflict and "PL008" in conflict
               for conflict in inventory.conflicts)
    assert inventory.by_requirement("selby.part.pl008") is not None
    assert inventory.by_requirement("selby.part.pl041") is None


# ======================================================================================
# 6. Every material-list row has an explicit disposition.
# ======================================================================================
def test_every_sarsfield_material_row_is_accounted_for():
    inventory = ProjectDeliverableInventory(
        project_id="fixture:sarsfield", scopes=(_sarsfield_scope(),))
    rows = inventory.material_list_rows
    assert len(rows) == 3
    assert {row.identity for row in rows} == {"002", "PL001", "PL062"}
    assert all(row.disposition in (DISPOSITION_REQUIRED, DISPOSITION_UNRESOLVED)
               for row in rows)
    assert all(row.citation for row in rows)
    assert all(row.requirement_id for row in rows)


# ======================================================================================
# 7. A material row does not automatically become a component sheet.
# ======================================================================================
def test_material_row_does_not_invent_a_component_sheet():
    _, _, material_rows = _a006_requirements()
    assert len(material_rows) == 5
    assert all(row.kind == KIND_MATERIAL_LIST_ROW for row in material_rows)
    assert all(row.disposition == DISPOSITION_UNRESOLVED for row in material_rows)
    assert not any(row.kind == KIND_PART_SHEET for row in material_rows)

    promoted = material_list_requirements_from_rows(
        [{"mark": "054X", "source_reference": "A006 page 6"}],
        scope_id="a006",
        confirmed_component_marks=("054X",),
    )
    assert promoted[0].disposition == DISPOSITION_REQUIRED


# ======================================================================================
# 8. Explicit assembly membership is distinguished from unresolved membership.
# ======================================================================================
def test_explicit_and_unresolved_assembly_membership_are_distinct():
    _, members, _ = _a006_requirements()
    by_mark = {requirement.identity: requirement for requirement in members}
    assert len(members) == 5
    assert all(requirement.kind == KIND_ASSEMBLY_MEMBER for requirement in members)
    assert by_mark["054X"].disposition == DISPOSITION_REQUIRED
    assert by_mark["CL006"].disposition == DISPOSITION_REQUIRED
    assert by_mark["PL032"].disposition == DISPOSITION_UNRESOLVED
    assert by_mark["PL032"].unresolved_conflicts
    assert "CONFLICTING_ASSEMBLY" in (by_mark["PL032"].disposition_reason or "")
    assert "approved membership" in (by_mark["PL032"].disposition_reason or "")


# ======================================================================================
# 9. Duplicate requirement IDs are rejected, never overwritten.
# ======================================================================================
def test_duplicate_requirement_ids_are_rejected():
    with pytest.raises(ValueError, match="duplicate requirement_id"):
        ProjectDeliverableInventory(
            project_id="P",
            scopes=(
                dataclasses.replace(_selby_scope(), scope_id="selby-a"),
                dataclasses.replace(_selby_scope(), scope_id="selby-b"),
            ),
        )

    duplicate = dataclasses.replace(
        _a006_requirements()[1][0],
        requirement_id="a006.assembly-member.054X",
    )
    with pytest.raises(ValueError, match="duplicate requirement_id"):
        ProjectDeliverableInventory(
            project_id="P",
            scopes=(),
            additional_requirements=(_a006_requirements()[1][0], duplicate),
        )


# ======================================================================================
# 10. Empty/partial inventory is never a verified complete project.
# ======================================================================================
def test_empty_or_partial_inventory_never_claims_complete():
    empty = ProjectDeliverableInventory(project_id="P", scopes=())
    assert empty.inventory_state == PROJECT_INVENTORY_EMPTY
    assert "COMPLETE" not in PROJECT_INVENTORY_STATES
    assert not hasattr(empty, "complete")
    assert not hasattr(empty, "verified_complete")

    partial = ProjectDeliverableInventory(
        project_id="P",
        scopes=(_selby_scope(),),
        conflicts=(SELBY_SHEET_005_SOURCE_ISSUE_NOTE,),
    )
    assert partial.inventory_state == PROJECT_INVENTORY_PARTIAL
    assert partial.as_dict()["inventory_state"] == PROJECT_INVENTORY_PARTIAL
    assert "not COMPLETE" in partial.as_dict()["inventory_state_meaning"]


# ======================================================================================
# A006 composition: pilot evidence is not project completeness.
# ======================================================================================
def test_a006_pilot_is_partial_and_keeps_its_conflicts():
    manifest, members, material_rows = _a006_requirements()
    inventory = ProjectDeliverableInventory(
        project_id="fixture:a006",
        scopes=(),
        additional_requirements=members + material_rows,
        limitations=tuple(manifest.get("limitations") or ()),
        conflicts=(
            "A006 pilot manifest is per-assembly evidence, not a project-complete register",
            "PL032 source membership/section conflict remains unresolved",
        ),
    )
    assert inventory.inventory_state == PROJECT_INVENTORY_PARTIAL
    assert "COMPLETE" not in PROJECT_INVENTORY_STATES
    assert len(inventory.assembly_members) == 5
    assert len(inventory.material_list_rows) == 5
    assert inventory.by_requirement("a006.assembly-member.PL032").is_unresolved
    assert inventory.by_requirement("a006.assembly-member.054X").is_required
    assert inventory.by_requirement("a006.material-row.054X").is_unresolved


def test_sarsfield_missing_deliverables_and_overall_remain_distinct():
    inventory = ProjectDeliverableInventory(
        project_id="fixture:sarsfield", scopes=(_sarsfield_scope(),))
    for requirement_id in (
        "sarsfield.connection.view-a-a",
        "sarsfield.part.pl062",
        "sarsfield.view.overall-elevation",
    ):
        requirement = inventory.by_requirement(requirement_id)
        assert requirement is not None, requirement_id
        assert requirement.disposition == DISPOSITION_REQUIRED
    view_b_b = inventory.by_requirement("sarsfield.connection.view-b-b")
    overall = inventory.by_requirement("sarsfield.view.overall-elevation")
    assert view_b_b is not None and overall is not None
    assert view_b_b.requirement_id != overall.requirement_id
    assert view_b_b.kind != overall.kind
    assert overall.identity == "OVERALL ELEVATION"
