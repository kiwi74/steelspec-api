"""SELBY C1136 SHEET 005 REV A — source-derived deliverable inventory.

This is the FIRST bounded inventory for Milestone 14A. It names exactly what the existing
sheet-005 package is expected to contain, with the source evidence for each requirement:

  * VIEW A-A and VIEW B-B connection drawings;
  * six single-part sheets (005, CL004, PL008, PL018, PL025, PL032);
  * six source material-list rows;
  * the source general notes;
  * the pinned source revision;
  * OVERALL ELEVATION and SECTION C-C as SUPPLEMENTAL SOURCE-REFERENCE VIEWS, never as
    fabrication artifacts.

SOURCE ISSUE
============
The inventory is pinned to the 32-page Rev A issue used by the existing Selby reference
(`ecc3481e...b145b`, page 5, 10/10/18). A locally available FOR CONSTRUCTION issue
(`FABs 20181108.pdf`, 36 pages) contains sheet 005 Rev 2, dated 08/11/18, with
`PL041 180X20FL 350` in place of `PL008 180X20FL 300`. This module RECORDS both issues
separately. It does NOT claim that Rev A is superseded merely because Rev 2 exists, and
it does not infer which governs from the revision number or date. With no explicit
supersession relationship or authorised human decision, the register reports a CONFLICT
and the coverage verdict is UNVERIFIED even when every Rev A artifact is present. No
content is substituted or merged.

WHAT IS NOT CLAIMED
===================
No engineering approval, dimensional correctness or fabrication readiness. The PL018
SECTION C-C representation remains UNVERIFIED; the supplemental views remain
source-reference illustrations.
"""
from __future__ import annotations

import datetime

from app.accuracy.selby_sheet_005 import (
    GENERAL_NOTES,
    SOURCE_CONNECTION_CITATIONS,
    SOURCE_DOCUMENT_SHA256,
    SOURCE_DRAWING_NUMBER,
    SOURCE_MATERIAL_LIST_CITATION,
    SOURCE_MEMBERS,
    SOURCE_OVERALL,
    SOURCE_PAGE_NUMBER,
    SOURCE_REVISION,
    SOURCE_ROWS,
    SOURCE_SECTION_CC,
)
from app.cad_engine.package_coverage import (
    DISPOSITION_REQUIRED,
    INVENTORY_COMPLETE,
    REQUIREMENT_CONNECTION_VIEW,
    REQUIREMENT_MATERIAL_LIST_ROW,
    REQUIREMENT_NOTES,
    REQUIREMENT_PART_SHEET,
    REQUIREMENT_SOURCE_REVISION,
    REQUIREMENT_SUPPLEMENTAL_VIEW,
    SOURCE_ISSUE_UNVERIFIED,
    PackageInventory,
    SourceDeliverableRequirement,
    UnresolvedItem,
)
from app.cad_engine.source_issue import (
    ISSUE_FOR_APPROVAL,
    ISSUE_FOR_CONSTRUCTION,
    SourceIssueIdentity,
)
from app.drawing_generator.selby_005_assembly_views import (
    OVERALL_DRAWING_NUMBER,
    PARENT_ASSEMBLY,
    PROJECT_ID,
    SECTION_CC_DRAWING_NUMBER,
)

__all__ = [
    "SELBY_SHEET_005_INVENTORY",
    "SELBY_SHEET_005_REV_A_ISSUE",
    "SELBY_SHEET_005_REV_2_ISSUE",
    "SELBY_SHEET_005_ISSUES",
    "SELBY_SHEET_005_UNRESOLVED_ITEMS",
    "SELBY_SHEET_005_LIMITATIONS",
    "SELBY_SHEET_005_SOURCE_ISSUE_NOTE",
]

#: The locally available FOR CONSTRUCTION issue's SHA-256, recorded as EVIDENCE. The
#: inventory does not infer a supersession relationship from its existence.
SELBY_REV_2_DOCUMENT_SHA256 = (
    "c7527b5023ab298ccacf2361c339c07a204188bd93334e37bfff8233d09b96f4")

SELBY_SHEET_005_REV_A_ISSUE = SourceIssueIdentity(
    document_sha256=SOURCE_DOCUMENT_SHA256,
    drawing_number=SOURCE_DRAWING_NUMBER,
    revision=SOURCE_REVISION,
    issue_status=ISSUE_FOR_APPROVAL,
    issue_date=datetime.date(2018, 10, 10),
    project_id=PROJECT_ID,
    citation="SELBY-C1136 sheet 005 rev A, page 5, title block (FOR APPROVAL, 10/10/18)",
)

SELBY_SHEET_005_REV_2_ISSUE = SourceIssueIdentity(
    document_sha256=SELBY_REV_2_DOCUMENT_SHA256,
    drawing_number=SOURCE_DRAWING_NUMBER,
    revision="2",
    issue_status=ISSUE_FOR_CONSTRUCTION,
    issue_date=datetime.date(2018, 11, 8),
    project_id=PROJECT_ID,
    citation=(
        "FABs 20181108.pdf page 5, sheet 005 Rev 2, 08/11/18: PL041 180X20FL grade 350 "
        "in place of PL008 180X20FL grade 300"),
)

SELBY_SHEET_005_ISSUES = (
    SELBY_SHEET_005_REV_A_ISSUE,
    SELBY_SHEET_005_REV_2_ISSUE,
)

SOURCE_ISSUE_NOTE = (
    "CONFLICT: the pinned source is sheet 005 Rev A (FABs.pdf, 10/10/18, PL008 grade 300), "
    "and a separate locally available FOR CONSTRUCTION issue (FABs 20181108.pdf, page 5, "
    "sheet 005 Rev 2, 08/11/18, PL041 grade 350) also exists. No explicit supersession "
    "relationship or authorised human decision establishes that either governs the other, "
    "so neither is chosen by revision number or date. The Rev A artifacts and the Rev 2 "
    "evidence remain separate; PL041 is never substituted for PL008."
)

#: The name declared in `__all__`; kept as an alias of the existing constant.
SELBY_SHEET_005_SOURCE_ISSUE_NOTE = SOURCE_ISSUE_NOTE

LIMITATIONS = (
    SOURCE_ISSUE_NOTE,
    "The pinned page 5 prints material-list rows, not individual part drawings; the six "
    "single-part-sheet requirements are the existing Selby package contract, not a "
    "source part-drawing set.",
    "OVERALL ELEVATION and SECTION C-C are source-reference views. Their reviewed 3D "
    "placements are not reconciled with the source fitting positions, so they are never "
    "counted as fabrication artifacts.",
    "This inventory is scoped to sheet 005 only; it is not a whole-project C1136 inventory.",
)

UNRESOLVED_ITEMS = (
    UnresolvedItem(
        item_id="selby.pl018-section-representation",
        summary=(
            "PL018 in SECTION C-C is drawn edge-on with undimensioned bolt heads; its "
            "2 X 18 layout is dimensioned only in VIEW B-B. The generated section keeps a "
            "single circle and states the representation is UNVERIFIED."
        ),
        source_citation=SOURCE_SECTION_CC["citation"],
        blocks_completeness=False,
    ),
    UnresolvedItem(
        item_id="selby.supplemental-views-source-reference",
        summary=(
            "OVERALL ELEVATION and SECTION C-C reproduce the source's stated layout but are "
            "not verified fabrication drawings; the reviewed 3D placements remain unreconciled."
        ),
        source_citation=SOURCE_OVERALL["citation"],
        blocks_completeness=False,
    ),
)

#: The names declared in `__all__`; kept as aliases of the existing constants.
SELBY_SHEET_005_LIMITATIONS = LIMITATIONS
SELBY_SHEET_005_UNRESOLVED_ITEMS = UNRESOLVED_ITEMS

_ROW_BY_MARK = {row[0]: row for row in SOURCE_ROWS}


def _row_citation(mark: str) -> str:
    quoted = _ROW_BY_MARK[mark][7]
    return (
        "SELBY-C1136 sheet 005 rev A, page 5, SHOP MATERIAL LIST FOR 1 ASSEMBLY: "
        f"{quoted!r}"
    )


def _requirement(
    requirement_id: str,
    kind: str,
    identity: str,
    citation: str,
    *,
    package_match: str | None = None,
    parent_assembly: str | None = None,
    text_evidence: tuple[str, ...] = (),
) -> SourceDeliverableRequirement:
    return SourceDeliverableRequirement(
        requirement_id=requirement_id,
        kind=kind,
        identity=identity,
        source_document_sha256=SOURCE_DOCUMENT_SHA256,
        source_page=SOURCE_PAGE_NUMBER,
        drawing_number=SOURCE_DRAWING_NUMBER,
        revision=SOURCE_REVISION,
        citation=citation,
        disposition=DISPOSITION_REQUIRED,
        package_match=package_match,
        parent_assembly=parent_assembly,
        text_evidence=text_evidence,
    )


_CONNECTION_REQUIREMENTS = (
    _requirement(
        "selby.connection.view-a-a",
        REQUIREMENT_CONNECTION_VIEW,
        "VIEW A-A",
        SOURCE_CONNECTION_CITATIONS["VIEW A-A"],
        package_match="VIEW-AA",
    ),
    _requirement(
        "selby.connection.view-b-b",
        REQUIREMENT_CONNECTION_VIEW,
        "VIEW B-B",
        SOURCE_CONNECTION_CITATIONS["VIEW B-B"],
        package_match="VIEW-BB",
    ),
)

_PART_REQUIREMENTS = tuple(
    _requirement(
        f"selby.part.{mark.lower()}",
        REQUIREMENT_PART_SHEET,
        mark,
        _row_citation(mark),
        package_match=mark,
    )
    for mark in SOURCE_MEMBERS
)

_MATERIAL_ROW_REQUIREMENTS = tuple(
    _requirement(
        f"selby.material-row.{mark.lower()}",
        REQUIREMENT_MATERIAL_LIST_ROW,
        mark,
        _row_citation(mark),
    )
    for mark in SOURCE_MEMBERS
)

_NOTES_REQUIREMENT = _requirement(
    "selby.notes.general",
    REQUIREMENT_NOTES,
    "general notes",
    "SELBY-C1136 sheet 005 rev A, page 5, notes block",
    text_evidence=GENERAL_NOTES,
)

_REVISION_REQUIREMENT = _requirement(
    "selby.source-revision",
    REQUIREMENT_SOURCE_REVISION,
    "005 Rev A",
    "SELBY-C1136 sheet 005 rev A, page 5, title block: '005 A'.",
)

_SUPPLEMENTAL_VIEW_REQUIREMENTS = (
    _requirement(
        "selby.view.overall-elevation",
        REQUIREMENT_SUPPLEMENTAL_VIEW,
        "OVERALL ELEVATION",
        SOURCE_OVERALL["citation"],
        package_match=OVERALL_DRAWING_NUMBER,
        parent_assembly=PARENT_ASSEMBLY,
    ),
    _requirement(
        "selby.view.section-c-c",
        REQUIREMENT_SUPPLEMENTAL_VIEW,
        "SECTION C-C",
        SOURCE_SECTION_CC["citation"],
        package_match=SECTION_CC_DRAWING_NUMBER,
        parent_assembly=PARENT_ASSEMBLY,
    ),
)

SELBY_SHEET_005_INVENTORY = PackageInventory(
    inventory_id="selby-c1136-005-rev-a",
    project_id=PROJECT_ID,
    source_document_sha256=SOURCE_DOCUMENT_SHA256,
    drawing_number=SOURCE_DRAWING_NUMBER,
    revision=SOURCE_REVISION,
    source_citation=(
        "SELBY-C1136 sheet 005 rev A, page 5, 32-page FABs.pdf "
        f"({SOURCE_MATERIAL_LIST_CITATION})"
    ),
    requirements=(
        *_CONNECTION_REQUIREMENTS,
        *_PART_REQUIREMENTS,
        *_MATERIAL_ROW_REQUIREMENTS,
        _NOTES_REQUIREMENT,
        _REVISION_REQUIREMENT,
        *_SUPPLEMENTAL_VIEW_REQUIREMENTS,
    ),
    state=INVENTORY_COMPLETE,
    # Applicability is not established by the existence of Rev 2. Identity/conflict is
    # computed by the explicit register, which has two current issues and no supersession.
    source_issue_status=SOURCE_ISSUE_UNVERIFIED,
    source_issue_note=SOURCE_ISSUE_NOTE,
    source_issue=SELBY_SHEET_005_REV_A_ISSUE,
    source_issues=SELBY_SHEET_005_ISSUES,
    unresolved_items=UNRESOLVED_ITEMS,
    limitations=LIMITATIONS,
)
