"""M1.11A — THE A007 REPRODUCTION SPECIFICATION: SYNTHETIC, OFFLINE PROOFS.

WHAT THIS FILE PROVES
=====================
The frozen specification in `app.cad_engine.a007_reproduction_spec` states exactly the
A007 drawing's printed facts, keeps every conflict visible and unresolved, separates
reproduction-specification evidence from structural-design evidence and comparison
evidence, and cannot acquire a READY, engineering-approved or fabrication-ready state.

Every test is hermetic: it reads the module's own constants, never a PDF, a capture
fixture, the network or a model. The source documents are pinned by SHA-256 only.
"""
from __future__ import annotations

import ast
import dataclasses
import json
from pathlib import Path

import pytest

from app.cad_engine import a007_reproduction_spec as module

SPEC = module.A007_REPRODUCTION_SPEC

EXPECTED_ROWS = {
    "006X": ("200X75PFC", "300+", 7821, 1),
    "032X": ("200X75PFC", "300+", 2772, 1),
    "035X": ("200X75PFC", "300+", 2777, 1),
    "PL013": ("75X12FL", "300+", 200, 2),
    "PL022": ("68X10PL", "300+", 175, 2),
    "PL026": ("90X6FL", "300+", 247, 2),
    "PL027": ("180X6FL", "300+", 246, 1),
    "PL038": ("75X10FL", "300+", 200, 2),
}

EXPECTED_DIMENSIONS = (
    ("elevation-overall-7821", 7821),
    ("elevation-inner-7645", 7645),
    ("elevation-left-end-88", 88),
    ("elevation-right-end-88", 88),
    ("elevation-left-chain-105", 105),
    ("elevation-left-chain-100", 100),
    ("elevation-left-member-2772", 2772),
    ("elevation-right-member-2777", 2777),
)


# ======================================================================================
# 1. The exact 8 rows / 12 occurrences and case-preserved values.
# ======================================================================================
def test_the_specification_has_exactly_eight_rows_and_twelve_occurrences():
    assert SPEC.row_count == 8
    assert len(SPEC.rows) == 8
    assert SPEC.occurrence_count == 12
    assert sum(row.quantity for row in SPEC.rows) == 12
    assert SPEC.marks == module.A007_MARKS == (
        "006X", "032X", "035X", "PL013", "PL022", "PL026", "PL027", "PL038")
    assert len(set(SPEC.marks)) == 8


def test_every_printed_value_and_case_sensitive_mark_is_preserved():
    assert {row.mark for row in SPEC.rows} == set(EXPECTED_ROWS)
    for row in SPEC.rows:
        assert (row.section, row.grade, row.length_mm, row.quantity) == (
            EXPECTED_ROWS[row.mark])
    # No case normalisation: the capture's lowercase variants are not the spec's marks.
    assert "006x" not in SPEC.marks
    assert "032x" not in SPEC.marks
    assert "035x" not in SPEC.marks
    assert {row.section for row in SPEC.rows} == {
        "200X75PFC", "75X12FL", "68X10PL", "90X6FL", "180X6FL", "75X10FL"}
    assert "200x75PFC" not in {row.section for row in SPEC.rows}


def test_the_eight_stated_elevation_dimensions_are_exact():
    assert tuple((d.dimension_id, d.value_mm) for d in SPEC.dimensions) == (
        EXPECTED_DIMENSIONS)
    assert tuple(d.value_mm for d in SPEC.dimensions) == (
        7821, 7645, 88, 88, 105, 100, 2772, 2777)
    assert [d.value_mm for d in SPEC.dimensions].count(88) == 2


def test_the_general_notes_are_the_printed_ones():
    assert tuple((n.note_id, n.text) for n in SPEC.notes) == (
        ("holes-22", "ALL HOLES 22 mm DIAM UNO"),
        ("welds-6mm", "ALL WELDS 6 mm CONT. F.W. (SP E48XX)UNO"),
        ("steel-grade", "STEEL GRADE 300+"),
    )


# ======================================================================================
# 2. Per-field provenance and evidence-class separation.
# ======================================================================================
def test_every_schedule_field_has_traceable_reproduction_provenance():
    for row in SPEC.rows:
        assert tuple(name for name, _ in row.field_provenance) == (
            module.SCHEDULE_ROW_FIELDS)
        assert len(row.field_provenance) == 5
        for field_name in module.SCHEDULE_ROW_FIELDS:
            provenance = row.provenance_for(field_name)
            assert provenance.evidence_class == (
                module.EVIDENCE_REPRODUCTION_SPECIFICATION)
            assert provenance.document_id == module.ASSY_DOCUMENT.document_id
            assert provenance.document_sha256 == module.ASSY_SHA256
            assert provenance.drawing_number == "A007"
            assert provenance.revision == "2"
            assert provenance.page_number == 7
            assert row.mark in provenance.citation
            # The citation names the field's own printed value.
            assert field_name.replace("_mm", "") in provenance.citation


def test_every_dimension_and_note_has_traceable_provenance():
    for dimension in SPEC.dimensions:
        provenance = dimension.provenance
        assert provenance.evidence_class == module.EVIDENCE_REPRODUCTION_SPECIFICATION
        assert provenance.document_sha256 == module.ASSY_SHA256
        assert provenance.drawing_number == "A007"
        assert provenance.revision == "2"
        assert provenance.page_number == 7
        assert str(dimension.value_mm) in provenance.citation
    for note in SPEC.notes:
        provenance = note.provenance
        assert provenance.evidence_class == module.EVIDENCE_REPRODUCTION_SPECIFICATION
        assert provenance.document_sha256 == module.ASSY_SHA256
        assert note.text in provenance.citation


def test_structural_and_reproduction_evidence_remain_distinct():
    reproduction_hashes = {
        provenance.document_sha256
        for row in SPEC.rows
        for _, provenance in row.field_provenance
    } | {d.provenance.document_sha256 for d in SPEC.dimensions} | {
        n.provenance.document_sha256 for n in SPEC.notes}
    assert reproduction_hashes == {module.ASSY_SHA256}

    assert SPEC.structural_facts
    for fact in SPEC.structural_facts:
        assert fact.provenance.evidence_class == module.EVIDENCE_STRUCTURAL_DESIGN
        assert fact.provenance.document_sha256 == module.STRUCTURAL_SHA256
        assert "A007" in fact.limits

    structural_hashes = {
        fact.provenance.document_sha256 for fact in SPEC.structural_facts}
    assert structural_hashes == {module.STRUCTURAL_SHA256}
    assert not (structural_hashes & reproduction_hashes)

    # No structural fact claims an A007 piece mark, length or quantity.
    assert not ({fact.mark for fact in SPEC.structural_facts} & set(SPEC.marks))
    for fact in SPEC.structural_facts:
        assert fact.stated_section
        assert fact.stated_section not in {
            row.section for row in SPEC.rows}


def test_the_structural_membership_and_detail_reference_absences_are_explicit():
    absences = {item.absence_id: item for item in SPEC.absences}
    assert set(absences) == {
        "structural-a007-membership",
        "s401-detail-to-a007",
        "mark-identity-not-inferred",
        "located-connection-geometry",
    }
    membership = absences["structural-a007-membership"]
    assert "No admitted structural S-series page states A007" in membership.statement
    assert {p.drawing_number for p in membership.evidence} == {
        "S101", "S102", "S103", "S401"}
    detail = absences["s401-detail-to-a007"]
    assert "No structural S401 detail is referenced by A007" in detail.statement
    assert "Detail 30/S102" in detail.statement
    assert "Detail 38/S101" in detail.statement
    assert all(item.evidence for item in SPEC.absences)


def test_documents_are_pinned_by_hash_revision_and_page():
    documents = {document.document_id: document for document in SPEC.documents}
    assert documents["sarsfield-assy"].sha256 == module.ASSY_SHA256
    assert documents["sarsfield-assy"].evidence_class == (
        module.EVIDENCE_REPRODUCTION_SPECIFICATION)
    assert documents["sarsfield-fabs"].sha256 == module.FABS_SHA256
    assert documents["sarsfield-ga"].sha256 == module.GA_SHA256
    assert documents["sarsfield-structural-38958"].sha256 == module.STRUCTURAL_SHA256
    assert documents["sarsfield-pfc-amendment-30-5-18"].sha256 == (
        module.PFC_AMENDMENT_SHA256)

    assy = documents["sarsfield-assy"].reference("A007", 7)
    assert (assy.revision, assy.page_number) == ("2", 7)
    fabs = documents["sarsfield-fabs"]
    assert fabs.reference("006X", 6).revision == "2"
    assert fabs.reference("032X", 26).revision == "2"
    assert fabs.reference("035X", 29).revision == "2"
    structural = documents["sarsfield-structural-38958"]
    assert structural.reference("S102", 5).revision == "F"
    assert structural.reference("S401", 12).revision == "E"
    amendment = documents["sarsfield-pfc-amendment-30-5-18"]
    assert amendment.reference("MSC-MARKUP-30-5-18", 1).revision == "UNSTATED"


# ======================================================================================
# 3. Every conflict remains visible and unresolved.
# ======================================================================================
def test_all_conflicts_are_visible_and_unresolved():
    assert len(SPEC.conflicts) == 7
    assert {c.conflict_id for c in SPEC.conflicts} == {
        "pl038-quantity",
        "hole-diameter-22-vs-14",
        "mark-case-006x-032x-035x",
        "capture-defect-pl022",
        "capture-defect-pl027",
        "capture-defect-pl013",
        "source-issue-governing-not-established",
    }
    for conflict in SPEC.conflicts:
        assert conflict.resolution == module.CONFLICT_UNRESOLVED
        assert conflict.statements
        assert conflict.summary
        assert conflict.as_mapping()["resolution"] == "UNRESOLVED"


def test_pl038_quantity_is_never_settled():
    conflict = next(
        c for c in SPEC.conflicts if c.conflict_id == "pl038-quantity")
    assert conflict.kind == "QUANTITY"
    assert [statement.value for statement in conflict.statements] == [2, 1, 1]
    assert {statement.provenance.document_sha256 for statement in conflict.statements} \
        == {module.ASSY_SHA256, module.FABS_SHA256}
    assert "No quantity is chosen" in conflict.summary


def test_hole_diameter_is_never_chosen():
    conflict = next(
        c for c in SPEC.conflicts if c.conflict_id == "hole-diameter-22-vs-14")
    assert conflict.kind == "HOLE_DIAMETER"
    assert [statement.value for statement in conflict.statements] == ["22 mm", "14 mm"]
    assert "No diameter is chosen" in conflict.summary
    assert "no hole is created" in conflict.summary


def test_mark_case_and_capture_defects_are_disclosed_not_repaired():
    conflicts = {conflict.conflict_id: conflict for conflict in SPEC.conflicts}

    mark_case = conflicts["mark-case-006x-032x-035x"]
    assert mark_case.kind == "MARK_CASE"
    assert [statement.value for statement in mark_case.statements] == [
        "006X", "032X", "035X"]
    notes = " ".join(mark_case.capture_notes)
    assert "006x" in notes and "032x" in notes and "035x" in notes
    assert "no mark is normalised" in mark_case.summary

    pl022 = " ".join(conflicts["capture-defect-pl022"].capture_notes)
    assert "71x12PL" in pl022 and "320" in pl022
    pl027 = " ".join(conflicts["capture-defect-pl027"].capture_notes)
    assert "180x6PL" in pl027
    pl013 = " ".join(conflicts["capture-defect-pl013"].capture_notes)
    assert "null section" in pl013 and "null length" in pl013 and "null quantity" in pl013

    source_issue = conflicts["source-issue-governing-not-established"]
    values = " ".join(str(statement.value) for statement in source_issue.statements)
    assert "30-04-18" in values and "30/5/18" in values
    assert "not established" in source_issue.summary


# ======================================================================================
# 4. No geometry, no readiness.
# ======================================================================================
def test_no_connection_geometry_hole_or_identity_is_created():
    assert SPEC.connection_geometry_established is False
    assert SPEC.holes_created == 0
    assert SPEC.mark_identity_inferred is False

    mapping = SPEC.as_mapping()
    for forbidden_key in (
        "coordinates",
        "member_positions",
        "component_placements",
        "weld_geometry",
        "hole_geometry",
        "bolt_group",
        "connection_geometry",
    ):
        assert forbidden_key not in mapping
    assert mapping["holes_created"] == 0
    assert mapping["connection_geometry_established"] is False

    located = next(
        item for item in SPEC.absences
        if item.absence_id == "located-connection-geometry")
    assert "No located weld" in located.statement
    assert "none is invented" in located.statement


def test_no_ready_approved_or_fabrication_ready_state_is_possible():
    assert SPEC.review_required is True
    assert SPEC.engineering_approved is False
    assert SPEC.fabrication_ready is False
    assert SPEC.readiness_claimed is False
    assert SPEC.state == module.STATE_SPECIFICATION_FROZEN == "SPECIFICATION_FROZEN"

    mapping = SPEC.as_mapping()
    assert mapping["review_required"] is True
    assert mapping["engineering_approved"] is False
    assert mapping["fabrication_ready"] is False
    assert mapping["readiness_claimed"] is False

    # Readiness is a constant property, not a constructor field: a caller cannot build
    # an approved or fabrication-ready specification.
    field_names = {
        field.name for field in dataclasses.fields(module.A007ReproductionSpecification)}
    assert not ({"engineering_approved", "fabrication_ready", "readiness_claimed"}
                & field_names)
    for value in mapping.values():
        if isinstance(value, str):
            assert value not in {"READY", "APPROVED", "FABRICATION_READY"}


# ======================================================================================
# 5. Immutability, determinism and the offline boundary.
# ======================================================================================
def test_the_specification_is_immutable():
    with pytest.raises(dataclasses.FrozenInstanceError):
        SPEC.schema = "changed"  # type: ignore[misc]
    with pytest.raises(dataclasses.FrozenInstanceError):
        SPEC.rows[0].mark = "changed"  # type: ignore[misc]
    with pytest.raises(dataclasses.FrozenInstanceError):
        SPEC.conflicts[0].resolution = "RESOLVED"  # type: ignore[misc]
    assert isinstance(SPEC.rows, tuple)
    assert isinstance(SPEC.rows[0].field_provenance, tuple)
    assert isinstance(SPEC.documents, tuple)


def test_repeated_specification_generation_is_deterministic():
    first = module.build_a007_reproduction_spec()
    second = module.build_a007_reproduction_spec()
    assert first == second
    assert first.as_mapping() == second.as_mapping()
    assert first.canonical_json() == second.canonical_json()
    assert first.fingerprint == second.fingerprint == SPEC.fingerprint
    assert len(first.fingerprint) == 64
    assert json.loads(first.canonical_json()) == first.as_mapping()


def test_the_module_is_pure_offline_and_calls_no_renderer_or_model():
    source = Path(module.__file__).read_text()
    tree = ast.parse(source)
    imported: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            imported.add(node.module or "")
    roots = {name.split(".")[0] for name in imported}
    assert roots <= {"__future__", "dataclasses", "hashlib", "json", "re", "typing"}
    for forbidden in (
        "app", "reportlab", "cadquery", "pypdf", "anthropic", "openai", "requests",
        "httpx", "subprocess", "sqlite3", "psycopg", "psycopg2", "supabase", "PIL",
    ):
        assert forbidden not in roots, forbidden

    # No file read, no model call, no rendering and no case normalisation.
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
            assert node.func.id != "open"
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
            assert node.func.attr not in {"upper", "lower", "casefold"}
