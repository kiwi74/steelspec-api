"""M1.11A — THE A007 REPRODUCTION SPECIFICATION (frozen evidence, no drawing).

WHAT THIS IS
============
The immutable, deterministic specification of ONE draftsperson drawing that SteelSpec
will reproduce:

    ASSY.pdf, drawing A007, revision 2, page 7
    SHA-256 ae5a9891062d1553b4157cc0c7f183886ff5ff386b838ad54de397a58ee93c14

The SOURCE-ROLE DECISION is recorded here, not inferred: A007 page 7 is the
`REPRODUCTION_SPECIFICATION`. It may supply the printed marks, sections, lengths,
quantities, dimensions and general notes needed to reproduce THAT drawing. It is NEVER
`STRUCTURAL_DESIGN_EVIDENCE`. The structural S-series (`38958_60 Sarsfield Structural
drawings.pdf`) remains `STRUCTURAL_DESIGN_EVIDENCE` and may only corroborate facts it
actually states. FABS/GA/PFC-amendment material is `COMPARISON_EVIDENCE` and is recorded
only where a conflict must remain visible; it changes no specification field.

WHAT IS FROZEN
==============
  * Exactly 8 printed schedule rows and 12 component occurrences.
  * Case-preserved marks: 006X, 032X, 035X, PL013, PL022, PL026, PL027, PL038.
  * Printed section descriptions, grades, lengths and quantities.
  * The eight stated elevation dimensions.
  * The general hole, weld and steel-grade notes.
  * PL038's quantity conflict (2 on A007 vs 1 + 1 on the two component sheets).
  * The 22 mm vs 14 mm hole discrepancy.
  * The known capture defects and mark-case discrepancies.
  * The absence of any structural A007 membership statement.
  * The absence of any established S401 detail-to-A007 reference.
  * Every source document's SHA-256, drawing identifier, revision and page.
  * Per-field evidence class and provenance.

WHAT IT REFUSES
===============
  * It does not infer a member identity from a similar mark.
  * It does not normalise case.
  * It does not resolve PL038's quantity.
  * It does not choose a hole diameter.
  * It does not infer connection geometry, a located weld, a bolt group or a hole.
  * It does not invent a dimension, coordinate, member length or assembly membership.
  * It does not permit an engineering-approved or fabrication-ready state: the
    readiness properties are constants, not constructor arguments.

This module is pure and offline. It imports only the standard library, reads no file,
calls no model, renders no PDF and writes nothing.
"""
from __future__ import annotations

import dataclasses
import hashlib
import json
import re
from typing import Any

__all__ = [
    "SCHEMA",
    "EVIDENCE_REPRODUCTION_SPECIFICATION",
    "EVIDENCE_STRUCTURAL_DESIGN",
    "EVIDENCE_COMPARISON",
    "EVIDENCE_CLASSES",
    "CONFLICT_UNRESOLVED",
    "CONFLICT_KINDS",
    "STATE_SPECIFICATION_FROZEN",
    "SCHEDULE_ROW_FIELDS",
    "ASSY_SHA256",
    "FABS_SHA256",
    "GA_SHA256",
    "STRUCTURAL_SHA256",
    "PFC_AMENDMENT_SHA256",
    "A007_MARKS",
    "A007_DIMENSION_VALUES",
    "PageReference",
    "SourceDocument",
    "Provenance",
    "ScheduleRow",
    "DimensionCallout",
    "GeneralNote",
    "ConflictStatement",
    "Conflict",
    "StructuralFact",
    "AbsenceStatement",
    "A007ReproductionSpecification",
    "ASSY_DOCUMENT",
    "FABS_DOCUMENT",
    "GA_DOCUMENT",
    "STRUCTURAL_DOCUMENT",
    "PFC_AMENDMENT_DOCUMENT",
    "DOCUMENTS",
    "A007_ROWS",
    "A007_ELEVATION_DIMENSIONS",
    "A007_GENERAL_NOTES",
    "A007_CONFLICTS",
    "A007_STRUCTURAL_FACTS",
    "A007_ABSENCES",
    "A007_REPRODUCTION_SPEC",
    "build_a007_reproduction_spec",
]

SCHEMA = "steelspec-a007-reproduction-spec-1"

#: The source-role vocabulary. A field's class records WHAT KIND OF EVIDENCE it is.
EVIDENCE_REPRODUCTION_SPECIFICATION = "REPRODUCTION_SPECIFICATION"
EVIDENCE_STRUCTURAL_DESIGN = "STRUCTURAL_DESIGN_EVIDENCE"
EVIDENCE_COMPARISON = "COMPARISON_EVIDENCE"
EVIDENCE_CLASSES = (
    EVIDENCE_REPRODUCTION_SPECIFICATION,
    EVIDENCE_STRUCTURAL_DESIGN,
    EVIDENCE_COMPARISON,
)

#: No conflict in this specification may carry any other value.
CONFLICT_UNRESOLVED = "UNRESOLVED"
CONFLICT_KINDS = (
    "QUANTITY",
    "HOLE_DIAMETER",
    "MARK_CASE",
    "CAPTURE_DEFECT",
    "SOURCE_ISSUE",
)

STATE_SPECIFICATION_FROZEN = "SPECIFICATION_FROZEN"

SCHEDULE_ROW_FIELDS = ("mark", "section", "grade", "length_mm", "quantity")

ASSY_SHA256 = "ae5a9891062d1553b4157cc0c7f183886ff5ff386b838ad54de397a58ee93c14"
FABS_SHA256 = "cd301684f04c6f4b67d90c0571006e9759d4393f6eda65ec131bf3953b5beb7a"
GA_SHA256 = "d3d11114b05e9cb741cd2c80022cfa4d22201256022c62448943abf4739ed11f"
STRUCTURAL_SHA256 = "2c46c0da17574e788c0160e84085146f7312eaa4deb914fd2108a381a680deb7"
PFC_AMENDMENT_SHA256 = "1a0b49620e20e46641d348333f00e021a6d96027d69ee7209d78160beca58d1a"

#: The 8 printed marks, in sheet order, exactly as the drawing prints them.
A007_MARKS = ("006X", "032X", "035X", "PL013", "PL022", "PL026", "PL027", "PL038")

#: The eight stated elevation dimensions, in sheet order. 88 is printed at both ends.
A007_DIMENSION_VALUES = (7821, 7645, 88, 88, 105, 100, 2772, 2777)

_SHA256 = re.compile(r"^[0-9a-f]{64}$")


def _text(value: Any, name: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{name} must be a non-empty string")
    return value


def _integer(value: Any, name: str, *, minimum: int = 1) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f"{name} must be an integer (got {value!r})")
    if value < minimum:
        raise ValueError(f"{name} must be >= {minimum} (got {value!r})")
    return value


def _sha256(value: Any, name: str) -> str:
    value = _text(value, name)
    if not _SHA256.match(value):
        raise ValueError(f"{name} must be a lowercase SHA-256 hex digest")
    return value


def _evidence_class(value: Any, name: str) -> str:
    value = _text(value, name)
    if value not in EVIDENCE_CLASSES:
        raise ValueError(f"{name} must be one of {EVIDENCE_CLASSES} (got {value!r})")
    return value


@dataclasses.dataclass(frozen=True)
class PageReference:
    """One drawing/revision/page the specification actually addresses."""

    drawing_number: str
    revision: str
    page_number: int
    citation: str

    def __post_init__(self) -> None:
        _text(self.drawing_number, "drawing_number")
        _text(self.revision, "revision")
        _integer(self.page_number, "page_number")
        _text(self.citation, "citation")

    def as_mapping(self) -> dict[str, Any]:
        return {
            "drawing_number": self.drawing_number,
            "revision": self.revision,
            "page_number": self.page_number,
            "citation": self.citation,
        }


@dataclasses.dataclass(frozen=True)
class SourceDocument:
    """A source document with its bytes identity and only the pages this spec uses."""

    document_id: str
    file_name: str
    sha256: str
    evidence_class: str
    role: str
    page_references: tuple[PageReference, ...]

    def __post_init__(self) -> None:
        _text(self.document_id, "document_id")
        _text(self.file_name, "file_name")
        _sha256(self.sha256, "sha256")
        _evidence_class(self.evidence_class, "evidence_class")
        _text(self.role, "role")
        if not self.page_references:
            raise ValueError(f"{self.document_id} must name at least one page")
        keys = [(ref.drawing_number, ref.page_number) for ref in self.page_references]
        if len(keys) != len(set(keys)):
            raise ValueError(f"{self.document_id} has duplicate page references")

    def reference(self, drawing_number: str, page_number: int) -> PageReference:
        for ref in self.page_references:
            if ref.drawing_number == drawing_number and ref.page_number == page_number:
                return ref
        raise KeyError(
            f"{self.document_id} does not pin {drawing_number!r} page {page_number}; "
            f"pinned: {[(r.drawing_number, r.page_number) for r in self.page_references]}")

    def as_mapping(self) -> dict[str, Any]:
        return {
            "document_id": self.document_id,
            "file_name": self.file_name,
            "sha256": self.sha256,
            "evidence_class": self.evidence_class,
            "role": self.role,
            "page_references": [ref.as_mapping() for ref in self.page_references],
        }


@dataclasses.dataclass(frozen=True)
class Provenance:
    """The address and evidence class of ONE field or statement."""

    document_id: str
    document_sha256: str
    drawing_number: str
    revision: str
    page_number: int
    evidence_class: str
    citation: str

    def __post_init__(self) -> None:
        _text(self.document_id, "document_id")
        _sha256(self.document_sha256, "document_sha256")
        _text(self.drawing_number, "drawing_number")
        _text(self.revision, "revision")
        _integer(self.page_number, "page_number")
        _evidence_class(self.evidence_class, "evidence_class")
        _text(self.citation, "citation")

    def as_mapping(self) -> dict[str, Any]:
        return {
            "document_id": self.document_id,
            "document_sha256": self.document_sha256,
            "drawing_number": self.drawing_number,
            "revision": self.revision,
            "page_number": self.page_number,
            "evidence_class": self.evidence_class,
            "citation": self.citation,
        }


def _provenance(
    document: SourceDocument,
    drawing_number: str,
    page_number: int,
    citation: str,
) -> Provenance:
    """Build provenance from a pinned page, never from a caller-supplied revision."""
    ref = document.reference(drawing_number, page_number)
    return Provenance(
        document_id=document.document_id,
        document_sha256=document.sha256,
        drawing_number=ref.drawing_number,
        revision=ref.revision,
        page_number=ref.page_number,
        evidence_class=document.evidence_class,
        citation=citation,
    )


@dataclasses.dataclass(frozen=True)
class ScheduleRow:
    """One printed A007 schedule row, with provenance for every field."""

    mark: str
    section: str
    grade: str
    length_mm: int
    quantity: int
    field_provenance: tuple[tuple[str, Provenance], ...]

    def __post_init__(self) -> None:
        _text(self.mark, "mark")
        _text(self.section, "section")
        _text(self.grade, "grade")
        _integer(self.length_mm, "length_mm")
        _integer(self.quantity, "quantity")
        names = tuple(name for name, _ in self.field_provenance)
        if names != SCHEDULE_ROW_FIELDS:
            raise ValueError(
                f"row {self.mark!r} provenance fields must be {SCHEDULE_ROW_FIELDS} "
                f"(got {names})")
        for name, provenance in self.field_provenance:
            _text(name, "field name")
            if not isinstance(provenance, Provenance):
                raise TypeError(f"row {self.mark!r} field {name!r} has no Provenance")
            if provenance.evidence_class != EVIDENCE_REPRODUCTION_SPECIFICATION:
                raise ValueError(
                    f"row {self.mark!r} field {name!r} must be "
                    f"{EVIDENCE_REPRODUCTION_SPECIFICATION}, not "
                    f"{provenance.evidence_class}")

    def provenance_for(self, field_name: str) -> Provenance:
        for name, provenance in self.field_provenance:
            if name == field_name:
                return provenance
        raise KeyError(f"row {self.mark!r} has no field {field_name!r}")

    def as_mapping(self) -> dict[str, Any]:
        return {
            "mark": self.mark,
            "section": self.section,
            "grade": self.grade,
            "length_mm": self.length_mm,
            "quantity": self.quantity,
            "field_provenance": {
                name: provenance.as_mapping()
                for name, provenance in self.field_provenance
            },
        }


@dataclasses.dataclass(frozen=True)
class DimensionCallout:
    """One of the eight dimensions the A007 elevation actually prints."""

    dimension_id: str
    value_mm: int
    printed_context: str
    provenance: Provenance

    def __post_init__(self) -> None:
        _text(self.dimension_id, "dimension_id")
        _integer(self.value_mm, "value_mm")
        _text(self.printed_context, "printed_context")
        if not isinstance(self.provenance, Provenance):
            raise TypeError("dimension provenance must be a Provenance")
        if self.provenance.evidence_class != EVIDENCE_REPRODUCTION_SPECIFICATION:
            raise ValueError("dimension provenance must be reproduction-specification")

    def as_mapping(self) -> dict[str, Any]:
        return {
            "dimension_id": self.dimension_id,
            "value_mm": self.value_mm,
            "printed_context": self.printed_context,
            "provenance": self.provenance.as_mapping(),
        }


@dataclasses.dataclass(frozen=True)
class GeneralNote:
    """One note printed in A007's general-notes block."""

    note_id: str
    text: str
    provenance: Provenance

    def __post_init__(self) -> None:
        _text(self.note_id, "note_id")
        _text(self.text, "text")
        if not isinstance(self.provenance, Provenance):
            raise TypeError("note provenance must be a Provenance")
        if self.provenance.evidence_class != EVIDENCE_REPRODUCTION_SPECIFICATION:
            raise ValueError("note provenance must be reproduction-specification")

    def as_mapping(self) -> dict[str, Any]:
        return {
            "note_id": self.note_id,
            "text": self.text,
            "provenance": self.provenance.as_mapping(),
        }


@dataclasses.dataclass(frozen=True)
class ConflictStatement:
    """One side of a conflict, with the source that states it."""

    value: Any
    provenance: Provenance
    note: str

    def __post_init__(self) -> None:
        if isinstance(self.value, bool) or not isinstance(self.value, (str, int)):
            raise ValueError("a conflict statement value must be a string or an integer")
        if isinstance(self.value, str):
            _text(self.value, "value")
        if not isinstance(self.provenance, Provenance):
            raise TypeError("conflict statement provenance must be a Provenance")
        _text(self.note, "note")

    def as_mapping(self) -> dict[str, Any]:
        return {
            "value": self.value,
            "provenance": self.provenance.as_mapping(),
            "note": self.note,
        }


@dataclasses.dataclass(frozen=True)
class Conflict:
    """A disagreement this specification must keep visible and unresolved."""

    conflict_id: str
    kind: str
    summary: str
    statements: tuple[ConflictStatement, ...]
    capture_notes: tuple[str, ...]
    resolution: str = CONFLICT_UNRESOLVED

    def __post_init__(self) -> None:
        _text(self.conflict_id, "conflict_id")
        _text(self.kind, "kind")
        if self.kind not in CONFLICT_KINDS:
            raise ValueError(f"unknown conflict kind {self.kind!r}")
        _text(self.summary, "summary")
        if not self.statements:
            raise ValueError(f"conflict {self.conflict_id!r} must state at least one side")
        for statement in self.statements:
            if not isinstance(statement, ConflictStatement):
                raise TypeError("conflict statements must be ConflictStatement records")
        for note in self.capture_notes:
            _text(note, "capture_note")
        if self.resolution != CONFLICT_UNRESOLVED:
            raise ValueError(
                f"conflict {self.conflict_id!r} must remain {CONFLICT_UNRESOLVED}; "
                f"got {self.resolution!r}")

    def as_mapping(self) -> dict[str, Any]:
        return {
            "conflict_id": self.conflict_id,
            "kind": self.kind,
            "summary": self.summary,
            "statements": [statement.as_mapping() for statement in self.statements],
            "capture_notes": list(self.capture_notes),
            "resolution": self.resolution,
        }


@dataclasses.dataclass(frozen=True)
class StructuralFact:
    """A fact the structural S-series actually states, with its limits stated."""

    fact_id: str
    mark: str
    stated_section: str
    provenance: Provenance
    limits: str

    def __post_init__(self) -> None:
        _text(self.fact_id, "fact_id")
        _text(self.mark, "mark")
        _text(self.stated_section, "stated_section")
        _text(self.limits, "limits")
        if not isinstance(self.provenance, Provenance):
            raise TypeError("structural fact provenance must be a Provenance")
        if self.provenance.evidence_class != EVIDENCE_STRUCTURAL_DESIGN:
            raise ValueError("structural fact provenance must be structural design")

    def as_mapping(self) -> dict[str, Any]:
        return {
            "fact_id": self.fact_id,
            "mark": self.mark,
            "stated_section": self.stated_section,
            "provenance": self.provenance.as_mapping(),
            "limits": self.limits,
        }


@dataclasses.dataclass(frozen=True)
class AbsenceStatement:
    """An explicit statement about evidence that does NOT exist."""

    absence_id: str
    statement: str
    evidence: tuple[Provenance, ...]

    def __post_init__(self) -> None:
        _text(self.absence_id, "absence_id")
        _text(self.statement, "statement")
        if not self.evidence:
            raise ValueError(f"absence {self.absence_id!r} must cite the pages checked")
        for provenance in self.evidence:
            if not isinstance(provenance, Provenance):
                raise TypeError("absence evidence must be Provenance records")

    def as_mapping(self) -> dict[str, Any]:
        return {
            "absence_id": self.absence_id,
            "statement": self.statement,
            "evidence": [provenance.as_mapping() for provenance in self.evidence],
        }


# ======================================================================================
# Documents — pinned by bytes identity, not by path.
# ======================================================================================
ASSY_DOCUMENT = SourceDocument(
    document_id="sarsfield-assy",
    file_name="ASSY.pdf",
    sha256=ASSY_SHA256,
    evidence_class=EVIDENCE_REPRODUCTION_SPECIFICATION,
    role="REPRODUCTION_TARGET",
    page_references=(
        PageReference(
            "A007", "2", 7,
            "ASSY.pdf page 7, drawing A007 revision 2, '1 REQ'D AS DRN MARKED A007'."),
    ),
)

FABS_DOCUMENT = SourceDocument(
    document_id="sarsfield-fabs",
    file_name="FABS.pdf",
    sha256=FABS_SHA256,
    evidence_class=EVIDENCE_COMPARISON,
    role="COMPARISON",
    page_references=(
        PageReference("006X", "2", 6, "FABS.pdf page 6, drawing 006X revision 2."),
        PageReference("032X", "2", 26, "FABS.pdf page 26, drawing 032X revision 2."),
        PageReference("035X", "2", 29, "FABS.pdf page 29, drawing 035X revision 2."),
    ),
)

GA_DOCUMENT = SourceDocument(
    document_id="sarsfield-ga",
    file_name="GA.pdf",
    sha256=GA_SHA256,
    evidence_class=EVIDENCE_COMPARISON,
    role="LOCATION_COMPARISON",
    page_references=(
        PageReference("GA2000", "2", 2, "GA.pdf page 2, GA2000 PLAN MAIN LEVEL, A007 shown."),
        PageReference("GA2001", "2", 3, "GA.pdf page 3, GA2001 PLAN ROOF TO UPPER LEVEL, A007 shown."),
        PageReference("GA2002", "2", 4, "GA.pdf page 4, GA2002 PLAN ALL, A007 shown."),
        PageReference("GA2100", "2", 5, "GA.pdf page 5, GA2100 VIEW ON GRID 7, A007 shown."),
        PageReference("GA2101", "2", 6, "GA.pdf page 6, GA2101 SECTION A-A, A007 shown."),
        PageReference("GA2105", "2", 10, "GA.pdf page 10, GA2105 SECTION D-D, A007 shown."),
    ),
)

STRUCTURAL_DOCUMENT = SourceDocument(
    document_id="sarsfield-structural-38958",
    file_name="38958_60 Sarsfield Structural drawings.pdf",
    sha256=STRUCTURAL_SHA256,
    evidence_class=EVIDENCE_STRUCTURAL_DESIGN,
    role="STRUCTURAL_DESIGN",
    page_references=(
        PageReference("S100", "F", 3, "Structural S100 page 3 revision F, column schedule."),
        PageReference("S101", "F", 4, "Structural S101 page 4 revision F, beam schedule."),
        PageReference("S102", "F", 5, "Structural S102 page 5 revision F, beam schedule."),
        PageReference("S103", "F", 6, "Structural S103 page 6 revision F, beam schedule."),
        PageReference("S401", "E", 12, "Structural S401 page 12 revision E, steel details."),
    ),
)

PFC_AMENDMENT_DOCUMENT = SourceDocument(
    document_id="sarsfield-pfc-amendment-30-5-18",
    file_name="PFC Connection Detail 30:5:18.pdf",
    sha256=PFC_AMENDMENT_SHA256,
    evidence_class=EVIDENCE_COMPARISON,
    role="AMENDMENT_REFERENCE",
    page_references=(
        PageReference(
            "MSC-MARKUP-30-5-18", "UNSTATED", 1,
            "PFC Connection Detail 30:5:18.pdf page 1, hand-marked '#38958 MSC markup "
            "30/5/18'; governing issue not established."),
    ),
)

DOCUMENTS = (
    ASSY_DOCUMENT,
    FABS_DOCUMENT,
    GA_DOCUMENT,
    STRUCTURAL_DOCUMENT,
    PFC_AMENDMENT_DOCUMENT,
)


# ======================================================================================
# The 8 rows — case, section, grade, length and quantity exactly as printed.
# ======================================================================================
def _row(
    mark: str,
    section: str,
    grade: str,
    length_mm: int,
    quantity: int,
) -> ScheduleRow:
    def provenance(statement: str) -> Provenance:
        return _provenance(
            ASSY_DOCUMENT, "A007", 7,
            f"ASSY.pdf page 7, A007 shop material list, row {mark!r}: {statement}.")

    return ScheduleRow(
        mark=mark,
        section=section,
        grade=grade,
        length_mm=length_mm,
        quantity=quantity,
        field_provenance=(
            ("mark", provenance(f"printed mark {mark!r}")),
            ("section", provenance(f"printed section {section!r}")),
            ("grade", provenance(f"printed grade {grade!r}")),
            ("length_mm", provenance(f"printed length {length_mm} mm")),
            ("quantity", provenance(f"printed quantity {quantity}")),
        ),
    )


A007_ROWS = (
    _row("006X", "200X75PFC", "300+", 7821, 1),
    _row("032X", "200X75PFC", "300+", 2772, 1),
    _row("035X", "200X75PFC", "300+", 2777, 1),
    _row("PL013", "75X12FL", "300+", 200, 2),
    _row("PL022", "68X10PL", "300+", 175, 2),
    _row("PL026", "90X6FL", "300+", 247, 2),
    _row("PL027", "180X6FL", "300+", 246, 1),
    _row("PL038", "75X10FL", "300+", 200, 2),
)


# ======================================================================================
# The eight stated elevation dimensions.
# ======================================================================================
def _dimension(
    dimension_id: str,
    value_mm: int,
    printed_context: str,
) -> DimensionCallout:
    return DimensionCallout(
        dimension_id=dimension_id,
        value_mm=value_mm,
        printed_context=printed_context,
        provenance=_provenance(
            ASSY_DOCUMENT, "A007", 7,
            f"ASSY.pdf page 7, A007 elevation: dimension {value_mm} mm "
            f"({printed_context})."),
    )


A007_ELEVATION_DIMENSIONS = (
    _dimension("elevation-overall-7821", 7821, "the upper overall dimension"),
    _dimension("elevation-inner-7645", 7645, "the dimension between the vertical members"),
    _dimension("elevation-left-end-88", 88, "the left-end offset"),
    _dimension("elevation-right-end-88", 88, "the right-end offset"),
    _dimension("elevation-left-chain-105", 105, "the left joint's upper vertical chain value"),
    _dimension("elevation-left-chain-100", 100, "the left joint's lower vertical chain value"),
    _dimension("elevation-left-member-2772", 2772, "the left vertical member length"),
    _dimension("elevation-right-member-2777", 2777, "the right vertical member length"),
)


# ======================================================================================
# The general notes.
# ======================================================================================
A007_GENERAL_NOTES = (
    GeneralNote(
        note_id="holes-22",
        text="ALL HOLES 22 mm DIAM UNO",
        provenance=_provenance(
            ASSY_DOCUMENT, "A007", 7,
            "ASSY.pdf page 7, A007 general notes: 'ALL HOLES 22 mm DIAM UNO'."),
    ),
    GeneralNote(
        note_id="welds-6mm",
        text="ALL WELDS 6 mm CONT. F.W. (SP E48XX)UNO",
        provenance=_provenance(
            ASSY_DOCUMENT, "A007", 7,
            "ASSY.pdf page 7, A007 general notes: 'ALL WELDS 6 mm CONT. F.W. "
            "(SP E48XX)UNO'."),
    ),
    GeneralNote(
        note_id="steel-grade",
        text="STEEL GRADE 300+",
        provenance=_provenance(
            ASSY_DOCUMENT, "A007", 7,
            "ASSY.pdf page 7, A007 general notes: 'STEEL GRADE 300+'."),
    ),
)


# ======================================================================================
# Conflicts — every one stays visible and UNRESOLVED.
# ======================================================================================
def _statement(value: Any, provenance: Provenance, note: str) -> ConflictStatement:
    return ConflictStatement(value=value, provenance=provenance, note=note)


_PL038_A007 = _provenance(
    ASSY_DOCUMENT, "A007", 7,
    "ASSY.pdf page 7, A007 shop material list: PL038 75X10FL, grade 300+, 200 mm, "
    "quantity 2.")
_PL038_032X = _provenance(
    FABS_DOCUMENT, "032X", 26,
    "FABS.pdf page 26, drawing 032X: PL038 75X10FL, 200 mm, quantity 1 for A007.")
_PL038_035X = _provenance(
    FABS_DOCUMENT, "035X", 29,
    "FABS.pdf page 29, drawing 035X: PL038 75X10FL, 200 mm, quantity 1 for A007.")

_HOLES_22 = _provenance(
    ASSY_DOCUMENT, "A007", 7,
    "ASSY.pdf page 7, A007 general notes: 'ALL HOLES 22 mm DIAM UNO'.")
_HOLES_14 = _provenance(
    FABS_DOCUMENT, "006X", 6,
    "FABS.pdf page 6, drawing 006X general notes: 'ALL HOLES 14 mm DIAM UNO'.")

_MARK_006X = _provenance(
    ASSY_DOCUMENT, "A007", 7, "ASSY.pdf page 7, A007 shop material list: printed '006X'.")
_MARK_032X = _provenance(
    ASSY_DOCUMENT, "A007", 7, "ASSY.pdf page 7, A007 shop material list: printed '032X'.")
_MARK_035X = _provenance(
    ASSY_DOCUMENT, "A007", 7, "ASSY.pdf page 7, A007 shop material list: printed '035X'.")

_PL022_A007 = _provenance(
    ASSY_DOCUMENT, "A007", 7,
    "ASSY.pdf page 7, A007 shop material list: PL022 68X10PL, 175 mm, quantity 2.")
_PL022_FABS = _provenance(
    FABS_DOCUMENT, "006X", 6,
    "FABS.pdf page 6, drawing 006X: PL022 68X10PL, 175 mm, quantity 2.")
_PL027_A007 = _provenance(
    ASSY_DOCUMENT, "A007", 7,
    "ASSY.pdf page 7, A007 shop material list: PL027 180X6FL, 246 mm, quantity 1.")
_PL027_FABS = _provenance(
    FABS_DOCUMENT, "006X", 6,
    "FABS.pdf page 6, drawing 006X: PL027 180X6FL, 246 mm, quantity 1.")
_PL013_A007 = _provenance(
    ASSY_DOCUMENT, "A007", 7,
    "ASSY.pdf page 7, A007 shop material list: PL013 75X12FL, 200 mm, quantity 2.")
_PL013_FABS = _provenance(
    FABS_DOCUMENT, "006X", 6,
    "FABS.pdf page 6, drawing 006X: PL013 75X12FL, 200 mm, quantity 2.")

_SOURCE_ISSUE_A007 = _provenance(
    ASSY_DOCUMENT, "A007", 7,
    "ASSY.pdf page 7, A007 title block: revision 2, 30-04-18, ISSUED FOR FABRICATION.")
_SOURCE_ISSUE_AMENDMENT = _provenance(
    PFC_AMENDMENT_DOCUMENT, "MSC-MARKUP-30-5-18", 1,
    "PFC Connection Detail 30:5:18.pdf page 1: hand-marked '#38958 MSC markup 30/5/18'.")

A007_CONFLICTS = (
    Conflict(
        conflict_id="pl038-quantity",
        kind="QUANTITY",
        summary=(
            "PL038 is stated as quantity 2 on A007 page 7 and as quantity 1 on each of "
            "FABS 032X page 26 and 035X page 29 (1 + 1). No quantity is chosen, no "
            "occurrence is reallocated and no component sheet is released."),
        statements=(
            _statement(2, _PL038_A007, "A007 states one row, quantity 2."),
            _statement(1, _PL038_032X, "032X states quantity 1 for A007."),
            _statement(1, _PL038_035X, "035X states quantity 1 for A007."),
        ),
        capture_notes=(),
    ),
    Conflict(
        conflict_id="hole-diameter-22-vs-14",
        kind="HOLE_DIAMETER",
        summary=(
            "A007 page 7 states 'ALL HOLES 22 mm DIAM UNO'; FABS 006X page 6 states "
            "'ALL HOLES 14 mm DIAM UNO'. No diameter is chosen and no hole is created."),
        statements=(
            _statement("22 mm", _HOLES_22, "A007 general note states 22 mm."),
            _statement("14 mm", _HOLES_14, "FABS 006X general note states 14 mm."),
        ),
        capture_notes=(),
    ),
    Conflict(
        conflict_id="mark-case-006x-032x-035x",
        kind="MARK_CASE",
        summary=(
            "The A007 sheet prints 006X, 032X and 035X. The committed ASSY page-7 "
            "capture records 006x, 032x and 035x. The printed case is preserved; no mark "
            "is normalised."),
        statements=(
            _statement("006X", _MARK_006X, "printed mark"),
            _statement("032X", _MARK_032X, "printed mark"),
            _statement("035X", _MARK_035X, "printed mark"),
        ),
        capture_notes=(
            "Committed capture tests/data/sarsfield_assy_page_extractions.json page 7 "
            "records '006x', '032x', '035x'; the sheet prints '006X', '032X', '035X'.",
        ),
    ),
    Conflict(
        conflict_id="capture-defect-pl022",
        kind="CAPTURE_DEFECT",
        summary=(
            "The committed FABS page-6 capture records PL022 as 71x12PL, 320 mm; A007 "
            "page 7 and FABS page 6 print 68X10PL, 175 mm. The capture is disclosed, not "
            "repaired."),
        statements=(
            _statement("68X10PL", _PL022_A007, "A007 prints 68X10PL."),
            _statement(175, _PL022_A007, "A007 prints 175 mm."),
            _statement("68X10PL", _PL022_FABS, "FABS 006X prints 68X10PL."),
            _statement(175, _PL022_FABS, "FABS 006X prints 175 mm."),
        ),
        capture_notes=(
            "Committed capture records '71x12PL' and 320 mm for PL022.",),
    ),
    Conflict(
        conflict_id="capture-defect-pl027",
        kind="CAPTURE_DEFECT",
        summary=(
            "The committed FABS page-6 capture records PL027 as 180x6PL; A007 page 7 and "
            "FABS page 6 print 180X6FL. The capture is disclosed, not repaired."),
        statements=(
            _statement("180X6FL", _PL027_A007, "A007 prints 180X6FL."),
            _statement(246, _PL027_A007, "A007 prints 246 mm."),
            _statement("180X6FL", _PL027_FABS, "FABS 006X prints 180X6FL."),
            _statement(246, _PL027_FABS, "FABS 006X prints 246 mm."),
        ),
        capture_notes=("Committed capture records '180x6PL' for PL027.",),
    ),
    Conflict(
        conflict_id="capture-defect-pl013",
        kind="CAPTURE_DEFECT",
        summary=(
            "The committed FABS page-6 capture records PL013 with a null section, null "
            "length and null quantity; A007 page 7 and FABS page 6 print 75X12FL, 200 mm, "
            "quantity 2. The capture is disclosed, not repaired."),
        statements=(
            _statement("75X12FL", _PL013_A007, "A007 prints 75X12FL."),
            _statement(200, _PL013_A007, "A007 prints 200 mm."),
            _statement(2, _PL013_A007, "A007 prints quantity 2."),
            _statement("75X12FL", _PL013_FABS, "FABS 006X prints 75X12FL."),
            _statement(200, _PL013_FABS, "FABS 006X prints 200 mm."),
            _statement(2, _PL013_FABS, "FABS 006X prints quantity 2."),
        ),
        capture_notes=(
            "Committed capture records null section, null length and null quantity for "
            "PL013.",),
    ),
    Conflict(
        conflict_id="source-issue-governing-not-established",
        kind="SOURCE_ISSUE",
        summary=(
            "A007 revision 2 is stamped 30-04-18 ISSUED FOR FABRICATION; whether it is "
            "the governing issue is not established. A later hand-marked PFC connection "
            "amendment dated 30/5/18 exists and is not applied here."),
        statements=(
            _statement(
                "REV 2 / 30-04-18 / ISSUED FOR FABRICATION", _SOURCE_ISSUE_A007,
                "A007 title block."),
            _statement(
                "MSC markup 30/5/18", _SOURCE_ISSUE_AMENDMENT,
                "Hand-marked amendment; governing status not established."),
        ),
        capture_notes=(),
    ),
)


# ======================================================================================
# Structural corroboration — only facts the S-series actually states.
# ======================================================================================
def _structural_fact(
    fact_id: str,
    mark: str,
    stated_section: str,
    drawing_number: str,
    page_number: int,
    citation: str,
    limits: str,
) -> StructuralFact:
    return StructuralFact(
        fact_id=fact_id,
        mark=mark,
        stated_section=stated_section,
        provenance=_provenance(
            STRUCTURAL_DOCUMENT, drawing_number, page_number, citation),
        limits=limits,
    )


_NO_A007_MEMBERSHIP = (
    "Section designation only. The sheet does not state A007, an A007 piece mark, an "
    "A007 length, an A007 quantity or assembly membership.")

A007_STRUCTURAL_FACTS = (
    _structural_fact(
        "s101-b6-250pfc", "B6", "250PFC", "S101", 4,
        "Structural S101 page 4, beam schedule: 'B6 250PFC'.",
        _NO_A007_MEMBERSHIP + " This differs from S102/S103 and is kept to show the "
        "schedule is sheet-specific."),
    _structural_fact(
        "s102-b6-200pfc", "B6", "200PFC", "S102", 5,
        "Structural S102 page 5, beam schedule: 'B6 200PFC'.", _NO_A007_MEMBERSHIP),
    _structural_fact(
        "s102-b7-200pfc", "B7", "200PFC", "S102", 5,
        "Structural S102 page 5, beam schedule: 'B7 200PFC'.", _NO_A007_MEMBERSHIP),
    _structural_fact(
        "s103-b6-200pfc", "B6", "200PFC", "S103", 6,
        "Structural S103 page 6, beam schedule: 'B6 200PFC'.", _NO_A007_MEMBERSHIP),
    _structural_fact(
        "s103-b7-200pfc", "B7", "200PFC", "S103", 6,
        "Structural S103 page 6, beam schedule: 'B7 200PFC'.", _NO_A007_MEMBERSHIP),
    _structural_fact(
        "s401-detail-30", "30/S102",
        "230PFC; 250PFC; 75x5 SHS; 89x6 SHS (C1); 10mm CAP PL; 10mm STIFFENER; "
        "6mm FWAR",
        "S401", 12,
        "Structural S401 page 12, DETAIL 30 / S102 (reviewed human region facts).",
        "Detail content only. No source states that Detail 30 belongs to A007, and A007 "
        "references no S401 detail; no member length, plate plan dimension, bolt group or "
        "located weld is established by this fact."),
)


# ======================================================================================
# Explicit absences.
# ======================================================================================
A007_ABSENCES = (
    AbsenceStatement(
        absence_id="structural-a007-membership",
        statement=(
            "No admitted structural S-series page states A007, its assembly membership, "
            "its piece marks, its lengths or its quantities. The structural facts in this "
            "specification are corroboration of section designations only."),
        evidence=(
            _provenance(
                STRUCTURAL_DOCUMENT, "S101", 4,
                "S101 page 4 checked: no A007 statement."),
            _provenance(
                STRUCTURAL_DOCUMENT, "S102", 5,
                "S102 page 5 checked: no A007 statement."),
            _provenance(
                STRUCTURAL_DOCUMENT, "S103", 6,
                "S103 page 6 checked: no A007 statement."),
            _provenance(
                STRUCTURAL_DOCUMENT, "S401", 12,
                "S401 page 12 checked: no A007 statement."),
        ),
    ),
    AbsenceStatement(
        absence_id="s401-detail-to-a007",
        statement=(
            "No structural S401 detail is referenced by A007, and no source establishes "
            "that Detail 30/S102 or Detail 38/S101 belongs to A007. No such link is "
            "inferred."),
        evidence=(
            _provenance(
                ASSY_DOCUMENT, "A007", 7,
                "A007 page 7 checked: sections A-A and B-B only; no S401 detail reference."),
            _provenance(
                STRUCTURAL_DOCUMENT, "S401", 12,
                "S401 page 12 carries Details 30 and 38; no A007 reference."),
        ),
    ),
    AbsenceStatement(
        absence_id="mark-identity-not-inferred",
        statement=(
            "No A007 piece mark is mapped to a structural B mark, to another member mark "
            "or to a catalogue identity by similar section. No identity is asserted."),
        evidence=(
            _provenance(
                ASSY_DOCUMENT, "A007", 7,
                "A007 page 7 prints piece marks 006X/032X/035X/PL0xx; no B-mark mapping."),
            _provenance(
                STRUCTURAL_DOCUMENT, "S102", 5,
                "S102 page 5 prints structural marks B6/B7; no A007 piece-mark mapping."),
        ),
    ),
    AbsenceStatement(
        absence_id="located-connection-geometry",
        statement=(
            "A007 states a general 6 mm weld note and local sections A-A/B-B only. No "
            "located weld, bolt group, hole position, member coordinate or 3D frame is "
            "established, and none is invented."),
        evidence=(
            _provenance(
                ASSY_DOCUMENT, "A007", 7,
                "A007 page 7: general weld note and sections A-A/B-B; no located geometry."),
        ),
    ),
)


# ======================================================================================
# The frozen specification.
# ======================================================================================
_REQUIRED_CONFLICT_IDS = frozenset({
    "pl038-quantity",
    "hole-diameter-22-vs-14",
    "mark-case-006x-032x-035x",
    "capture-defect-pl022",
    "capture-defect-pl027",
    "capture-defect-pl013",
    "source-issue-governing-not-established",
})
_REQUIRED_ABSENCE_IDS = frozenset({
    "structural-a007-membership",
    "s401-detail-to-a007",
    "mark-identity-not-inferred",
    "located-connection-geometry",
})
_REQUIRED_NOTE_IDS = ("holes-22", "welds-6mm", "steel-grade")
_REQUIRED_DIMENSION_IDS = (
    "elevation-overall-7821",
    "elevation-inner-7645",
    "elevation-left-end-88",
    "elevation-right-end-88",
    "elevation-left-chain-105",
    "elevation-left-chain-100",
    "elevation-left-member-2772",
    "elevation-right-member-2777",
)


@dataclasses.dataclass(frozen=True)
class A007ReproductionSpecification:
    """The complete frozen A007 reproduction specification.

    Readiness is deliberately not a field: `engineering_approved` and
    `fabrication_ready` are constant properties, so no caller can construct an approved
    or fabrication-ready specification.
    """

    schema: str
    target_document: SourceDocument
    documents: tuple[SourceDocument, ...]
    rows: tuple[ScheduleRow, ...]
    dimensions: tuple[DimensionCallout, ...]
    notes: tuple[GeneralNote, ...]
    conflicts: tuple[Conflict, ...]
    structural_facts: tuple[StructuralFact, ...]
    absences: tuple[AbsenceStatement, ...]

    def __post_init__(self) -> None:
        if self.schema != SCHEMA:
            raise ValueError(f"schema must be {SCHEMA!r}")
        if not self.documents:
            raise ValueError("documents must not be empty")
        document_ids = [document.document_id for document in self.documents]
        if len(document_ids) != len(set(document_ids)):
            raise ValueError("document ids must be unique")
        if self.target_document.document_id not in document_ids:
            raise ValueError("the target document must appear in documents")
        if self.target_document.evidence_class != EVIDENCE_REPRODUCTION_SPECIFICATION:
            raise ValueError("the target document must be the reproduction specification")
        if not any(d.evidence_class == EVIDENCE_STRUCTURAL_DESIGN
                   for d in self.documents):
            raise ValueError("at least one structural-design document is required")
        if not any(d.evidence_class == EVIDENCE_COMPARISON for d in self.documents):
            raise ValueError("at least one comparison document is required")

        if len(self.rows) != 8:
            raise ValueError(f"exactly 8 rows are required (got {len(self.rows)})")
        marks = tuple(row.mark for row in self.rows)
        if marks != A007_MARKS:
            raise ValueError(f"row marks must be {A007_MARKS} (got {marks})")
        if sum(row.quantity for row in self.rows) != 12:
            raise ValueError("the 8 rows must total exactly 12 occurrences")

        if len(self.dimensions) != 8:
            raise ValueError(
                f"exactly 8 elevation dimensions are required "
                f"(got {len(self.dimensions)})")
        if tuple(d.value_mm for d in self.dimensions) != A007_DIMENSION_VALUES:
            raise ValueError(
                f"elevation dimensions must be {A007_DIMENSION_VALUES}")
        if tuple(d.dimension_id for d in self.dimensions) != _REQUIRED_DIMENSION_IDS:
            raise ValueError("the elevation dimension ids are not the pinned set")

        if tuple(note.note_id for note in self.notes) != _REQUIRED_NOTE_IDS:
            raise ValueError(f"note ids must be {_REQUIRED_NOTE_IDS}")

        conflict_ids = [conflict.conflict_id for conflict in self.conflicts]
        if len(conflict_ids) != len(set(conflict_ids)):
            raise ValueError("conflict ids must be unique")
        if set(conflict_ids) != _REQUIRED_CONFLICT_IDS:
            raise ValueError(
                f"conflicts must be exactly {sorted(_REQUIRED_CONFLICT_IDS)}; "
                f"got {sorted(conflict_ids)}")

        fact_ids = [fact.fact_id for fact in self.structural_facts]
        if len(fact_ids) != len(set(fact_ids)):
            raise ValueError("structural fact ids must be unique")
        for fact in self.structural_facts:
            if fact.provenance.evidence_class != EVIDENCE_STRUCTURAL_DESIGN:
                raise ValueError("structural facts must be structural-design evidence")

        absence_ids = [absence.absence_id for absence in self.absences]
        if set(absence_ids) != _REQUIRED_ABSENCE_IDS:
            raise ValueError(
                f"absences must be exactly {sorted(_REQUIRED_ABSENCE_IDS)}; "
                f"got {sorted(absence_ids)}")

        for row in self.rows:
            for field_name in SCHEDULE_ROW_FIELDS:
                provenance = row.provenance_for(field_name)
                if provenance.evidence_class != EVIDENCE_REPRODUCTION_SPECIFICATION:
                    raise ValueError(
                        f"row {row.mark!r} field {field_name!r} is not "
                        "reproduction-specification evidence")
        for dimension in self.dimensions:
            if dimension.provenance.evidence_class != EVIDENCE_REPRODUCTION_SPECIFICATION:
                raise ValueError("dimension provenance is not reproduction evidence")
        for note in self.notes:
            if note.provenance.evidence_class != EVIDENCE_REPRODUCTION_SPECIFICATION:
                raise ValueError("note provenance is not reproduction evidence")

    @property
    def row_count(self) -> int:
        return len(self.rows)

    @property
    def occurrence_count(self) -> int:
        return sum(row.quantity for row in self.rows)

    @property
    def marks(self) -> tuple[str, ...]:
        return tuple(row.mark for row in self.rows)

    # Readiness is a constant, never a constructor argument.
    @property
    def review_required(self) -> bool:
        return True

    @property
    def engineering_approved(self) -> bool:
        return False

    @property
    def fabrication_ready(self) -> bool:
        return False

    @property
    def connection_geometry_established(self) -> bool:
        return False

    @property
    def holes_created(self) -> int:
        return 0

    @property
    def mark_identity_inferred(self) -> bool:
        return False

    @property
    def readiness_claimed(self) -> bool:
        return False

    @property
    def comparison_phase_started(self) -> bool:
        return False

    @property
    def state(self) -> str:
        return STATE_SPECIFICATION_FROZEN

    def as_mapping(self) -> dict[str, Any]:
        return {
            "schema": self.schema,
            "state": self.state,
            "readiness_claimed": self.readiness_claimed,
            "review_required": self.review_required,
            "engineering_approved": self.engineering_approved,
            "fabrication_ready": self.fabrication_ready,
            "connection_geometry_established": self.connection_geometry_established,
            "holes_created": self.holes_created,
            "mark_identity_inferred": self.mark_identity_inferred,
            "comparison_phase_started": self.comparison_phase_started,
            "target_document": self.target_document.as_mapping(),
            "documents": [document.as_mapping() for document in self.documents],
            "row_count": self.row_count,
            "occurrence_count": self.occurrence_count,
            "marks": list(self.marks),
            "rows": [row.as_mapping() for row in self.rows],
            "dimension_count": len(self.dimensions),
            "dimensions": [dimension.as_mapping() for dimension in self.dimensions],
            "notes": [note.as_mapping() for note in self.notes],
            "conflicts": [conflict.as_mapping() for conflict in self.conflicts],
            "structural_facts": [fact.as_mapping() for fact in self.structural_facts],
            "absences": [absence.as_mapping() for absence in self.absences],
        }

    def canonical_json(self) -> str:
        """The deterministic serialisation whose digest is the specification identity."""
        return json.dumps(
            self.as_mapping(), sort_keys=True, separators=(",", ":"), ensure_ascii=False)

    @property
    def fingerprint(self) -> str:
        return hashlib.sha256(self.canonical_json().encode("utf-8")).hexdigest()


def build_a007_reproduction_spec() -> A007ReproductionSpecification:
    """Build the frozen specification. Deterministic and side-effect free."""
    return A007ReproductionSpecification(
        schema=SCHEMA,
        target_document=ASSY_DOCUMENT,
        documents=DOCUMENTS,
        rows=A007_ROWS,
        dimensions=A007_ELEVATION_DIMENSIONS,
        notes=A007_GENERAL_NOTES,
        conflicts=A007_CONFLICTS,
        structural_facts=A007_STRUCTURAL_FACTS,
        absences=A007_ABSENCES,
    )


A007_REPRODUCTION_SPEC = build_a007_reproduction_spec()
