"""SARSFIELD FABS DRAWING 002 REV 2 — source-derived deliverable inventory.

The SECOND bounded inventory for Milestone 14A. It represents page 2 of the pinned
FABS drawing 002 Rev 2 exactly as the source and the recorded capture establish it:

  * VIEW A-A (002 + PL062, welded, `1 x 26`);
  * VIEW B-B (002 + PL001, bolted, `4 x 22`);
  * part/fitting sheets for 002, PL001 and PL062;
  * the three source material-list rows;
  * the source notes, revision and overall elevation (2306 O/ALL).

The generated package currently demonstrates VIEW B-B and the 002/PL001 part sheets. The
inventory therefore reports VIEW A-A, PL062 and the overall elevation as MISSING. It does
not infer them, does not generate them, and does not treat the absence as acceptable.

KNOWN CONFLICTS ARE RECORDED, NOT RESOLVED
==========================================
  * general note `ALL HOLES 20 mm DIAM UNO` vs detail `4 x 22`;
  * plate grade `300+` vs general `STEEL GRADE 450`;
  * source overall 2306 mm vs the generated B-B envelope 2296 mm (the 10 mm PL062 A-A
    contribution is not modelled);
  * source-issue applicability (Rev 2 is evidenced, but governance is not established);
  * PL001 is a component detail, not an approved fabrication drawing;
  * the welded A-A connection path is not modelled by the current END_PLATE-only CAD path.

These are recorded as blocking unresolved items. The inventory does not choose a winner,
does not print a substitute value and does not claim completeness.

SCOPE
=====
Drawing 002 page 2 only. The wider 139-mark FABS/ASSY/FITS project is outside this
inventory; no whole-project discovery is performed here.
"""
from __future__ import annotations

import datetime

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
from app.cad_engine.source_issue import ISSUE_UNKNOWN, SourceIssueIdentity

__all__ = [
    "SARSFIELD_002_INVENTORY",
    "SARSFIELD_002_REV_2_ISSUE",
    "SARSFIELD_002_SOURCE_ISSUE_NOTE",
    "SARSFIELD_002_UNRESOLVED_ITEMS",
    "SARSFIELD_002_LIMITATIONS",
    "SARSFIELD_002_ENGINEERING_LIMITATIONS",
]

SOURCE_DOCUMENT_SHA256 = (
    "cd301684f04c6f4b67d90c0571006e9759d4393f6eda65ec131bf3953b5beb7a")
SOURCE_PAGE_NUMBER = 2
SOURCE_DRAWING_NUMBER = "002"
SOURCE_REVISION = "2"
SOURCE_DRAWING_ID = "SARSFIELD-FABS"
PROJECT_ID = "PROJ-SARSFIELD-002"
SOURCE_CITATION = "SARSFIELD FABS drawing 002 rev 2, page 2"

#: The exact source issue the inventory is pinned to. Its title block says REV 2 / ISSUED
#: FOR FABRICATION; the closed issue-status vocabulary has no exact FOR_FABRICATION value,
#: so UNKNOWN is preserved rather than mapping it to a status the source did not state.
SARSFIELD_002_REV_2_ISSUE = SourceIssueIdentity(
    document_sha256=SOURCE_DOCUMENT_SHA256,
    drawing_number=SOURCE_DRAWING_NUMBER,
    revision=SOURCE_REVISION,
    issue_status=ISSUE_UNKNOWN,
    issue_date=datetime.date(2018, 4, 30),
    project_id=PROJECT_ID,
    citation=(
        "SARSFIELD FABS drawing 002 rev 2, page 2, title block (ISSUED FOR FABRICATION, "
        "30/04/18)"),
)

SARSFIELD_002_SOURCE_ISSUE_NOTE = (
    "Rev 2 is the pinned source evidence, but whether it is the governing/applicable "
    "issue is not established by the revision label or date. No approval is inferred; "
    "FOR_CONSTRUCTION/FOR_APPROVAL would not be APPROVED. The source evidence is kept "
    "separate from the applicability decision."
)

#: (mark, section, grade, length_mm, quantity, source_weight_kg)
SOURCE_ROWS = (
    ("002", "89X6.0SHS", "450", 2286, 1, 33.6),
    ("PL001", "250X10FL", "300+", 210, 1, 4.1),
    ("PL062", "90X10FL", "300+", 160, 1, 1.1),
)

NOTES = (
    "ALL HOLES 20 mm DIAM UNO",
    "ALL WELDS 6 mm CONT. F.W. (SP E48XX)UNO",
    "TOTAL WEIGHT 38.9 kg.",
    "STEEL GRADE 450",
)

LIMITATIONS = (
    "This inventory is scoped to FABS drawing 002 page 2 only; the 139-mark "
    "FABS/ASSY/FITS project is not represented.",
    "The source material list has no surface-area column; no area is stated or invented.",
    "VIEW A-A is a welded 002+PL062 connection. The current CAD path supports only a "
    "reviewed END_PLATE connection with a plate and holes; whether A-A/PL062 is required "
    "remains unresolved rather than being silently omitted.",
    "The source revision is Rev 2. It must be carried into the generated title block when "
    "the source-issue path is used; no default REV A is accepted on that path.",
)

UNRESOLVED_ITEMS = (
    UnresolvedItem(
        item_id="sarsfield.hole-diameter-20-vs-22",
        summary=(
            "The general note states ALL HOLES 20 mm DIAM UNO while the connection detail "
            "states 4 x 22. The detail value is printed; the conflict is not resolved."
        ),
        source_citation=f"{SOURCE_CITATION}, notes block and VIEW B-B detail",
    ),
    UnresolvedItem(
        item_id="sarsfield.plate-grade-300plus-vs-450",
        summary=(
            "The PL001 material row states grade 300+ while the general note states "
            "STEEL GRADE 450; the connection material is NOT SPECIFIED. No grade is chosen."
        ),
        source_citation=f"{SOURCE_CITATION}, material list and notes block",
    ),
    UnresolvedItem(
        item_id="sarsfield.overall-2306-vs-b-b-2296",
        summary=(
            "The source overall is 2306 O/ALL (PL062 10 + 002 2286 + PL001 10); the "
            "generated B-B envelope states 2296 and carries an envelope note. The overall "
            "deliverable is not generated and the 10 mm PL062 contribution is not modelled."
        ),
        source_citation=f"{SOURCE_CITATION}, overall elevation '2306 O/ALL'",
    ),
    UnresolvedItem(
        item_id="sarsfield.source-issue-applicability",
        summary=(
            "Rev 2 is the pinned source evidence, but no explicit relationship or "
            "authorised decision establishes that it is the governing/applicable issue. "
            "No approval is inferred from the revision label or date."
        ),
        source_citation=f"{SOURCE_CITATION}, title block '002 2'",
    ),
    UnresolvedItem(
        item_id="sarsfield.pl001-component-representation",
        summary=(
            "PL001 is delivered as a component plate detail, not an approved fabrication "
            "drawing. Its SOURCE line, SOURCE MASS 4.1 kg and SOURCE AREA NOT RECORDED are "
            "printed; the sheet remains a demonstrator, not an approval."
        ),
        source_citation=f"{SOURCE_CITATION}, PL001 material row and component detail",
    ),
    UnresolvedItem(
        item_id="sarsfield.view-a-a-welded-path",
        summary=(
            "VIEW A-A joins 002 and PL062 with a welded connection. The current CAD path "
            "supports only a reviewed END_PLATE connection; the requirement status of "
            "A-A/PL062 is uncertain and is recorded as unresolved."
        ),
        source_citation=f"{SOURCE_CITATION}, VIEW A-A '1 x 26' and PL062 row",
    ),
)

#: The names declared in `__all__`; kept as aliases of the existing constants.
SARSFIELD_002_LIMITATIONS = LIMITATIONS
SARSFIELD_002_UNRESOLVED_ITEMS = UNRESOLVED_ITEMS


def _engineering_limitation(item: UnresolvedItem) -> str:
    """One recorded unresolved source item as a production limitation string.

    The item's own summary and source citation are carried verbatim. This function only
    formats them for the acceptance/package readiness record; it never chooses a value.
    """
    return f"UNRESOLVED {item.item_id}: {item.summary} SOURCE: {item.source_citation}"


#: KNOWN UNRESOLVED Sarsfield 002 source conflicts, rendered for the production
#: acceptance/package/7AS `engineering_limitations` channel. Non-blocking reporting data:
#: it never changes an acceptance status and never becomes an engineering decision.
SARSFIELD_002_ENGINEERING_LIMITATIONS = tuple(
    _engineering_limitation(item) for item in UNRESOLVED_ITEMS)


def _row(mark: str) -> tuple[str, str, str, int, int, float]:
    return next(row for row in SOURCE_ROWS if row[0] == mark)


def _row_citation(mark: str) -> str:
    _mark, section, grade, length, quantity, weight = _row(mark)
    return (
        f"{SOURCE_CITATION}, material list row "
        f"'{mark} {section} {grade} {length} {quantity} {weight}'"
    )


def _requirement(
    requirement_id: str,
    kind: str,
    identity: str,
    citation: str,
    *,
    package_match: str | None = None,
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
        text_evidence=text_evidence,
    )


_CONNECTION_REQUIREMENTS = (
    _requirement(
        "sarsfield.connection.view-a-a",
        REQUIREMENT_CONNECTION_VIEW,
        "VIEW A-A",
        f"{SOURCE_CITATION}, VIEW A-A: '1 x 26'; connects 002 and PL062 (welded).",
        package_match="VIEW-AA",
    ),
    _requirement(
        "sarsfield.connection.view-b-b",
        REQUIREMENT_CONNECTION_VIEW,
        "VIEW B-B",
        f"{SOURCE_CITATION}, VIEW B-B: '4 x 22'; PL001 250X10FL; 70|70 pattern.",
        package_match="VIEW-BB",
    ),
)

_PART_REQUIREMENTS = tuple(
    _requirement(
        f"sarsfield.part.{mark.lower()}",
        REQUIREMENT_PART_SHEET,
        mark,
        _row_citation(mark),
        package_match=mark,
    )
    for mark, _section, _grade, _length, _quantity, _weight in SOURCE_ROWS
)

_MATERIAL_ROW_REQUIREMENTS = tuple(
    _requirement(
        f"sarsfield.material-row.{mark.lower()}",
        REQUIREMENT_MATERIAL_LIST_ROW,
        mark,
        _row_citation(mark),
    )
    for mark, _section, _grade, _length, _quantity, _weight in SOURCE_ROWS
)

_NOTES_REQUIREMENT = _requirement(
    "sarsfield.notes.general",
    REQUIREMENT_NOTES,
    "general notes",
    f"{SOURCE_CITATION}, notes block",
    text_evidence=NOTES,
)

_REVISION_REQUIREMENT = _requirement(
    "sarsfield.source-revision",
    REQUIREMENT_SOURCE_REVISION,
    "002 Rev 2",
    f"{SOURCE_CITATION}, title block: '002 2'.",
)

_OVERALL_REQUIREMENT = _requirement(
    "sarsfield.view.overall-elevation",
    REQUIREMENT_SUPPLEMENTAL_VIEW,
    "OVERALL ELEVATION",
    f"{SOURCE_CITATION}, overall elevation: '2306 O/ALL'.",
)

SARSFIELD_002_INVENTORY = PackageInventory(
    inventory_id="sarsfield-fabs-002-rev-2",
    project_id=PROJECT_ID,
    source_document_sha256=SOURCE_DOCUMENT_SHA256,
    drawing_number=SOURCE_DRAWING_NUMBER,
    revision=SOURCE_REVISION,
    source_citation=SOURCE_CITATION,
    requirements=(
        *_CONNECTION_REQUIREMENTS,
        *_PART_REQUIREMENTS,
        *_MATERIAL_ROW_REQUIREMENTS,
        _NOTES_REQUIREMENT,
        _REVISION_REQUIREMENT,
        _OVERALL_REQUIREMENT,
    ),
    state=INVENTORY_COMPLETE,
    # Source evidence is Rev 2, but applicability/governance is not established.
    source_issue_status=SOURCE_ISSUE_UNVERIFIED,
    source_issue_note=SARSFIELD_002_SOURCE_ISSUE_NOTE,
    source_issue=SARSFIELD_002_REV_2_ISSUE,
    source_issues=(SARSFIELD_002_REV_2_ISSUE,),
    unresolved_items=UNRESOLVED_ITEMS,
    limitations=LIMITATIONS,
)
