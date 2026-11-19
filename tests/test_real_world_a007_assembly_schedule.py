"""SARSFIELD A007 — SOURCE-GROUNDED MEMBERSHIP AND OCCURRENCES.

WHAT THIS FILE PROVES
=====================
The A007 assembly sheet (ASSY.pdf page 7, revision 2) states exactly eight component
rows for one assembly.  Composed through the EXISTING project-wide boundary with only
that document recorded, the schedule is COMPLETE and the authoritative placement binder
accepts all twelve occurrences against it — with no membership decision, no synthetic
approval and no inferred assembly reference.

WHAT IT ALSO PINS
=================
The REAL project holds more than the assembly sheet.  Composed across ASSY and FABS the
schedule is CONFLICTED: three PSC marks collide by letter case (the ASSY capture
lowercases the printed X) and PL038's quantity is stated as 2 on the assembly sheet but
1 + 1 on the two component sheets.  The composer records that conflict, refuses to sum
or choose, and the binder refuses PL038.  There is no quantity-decision mechanism in
the current model, so A007 cannot become a clean project-wide schedule.

THE CAPTURE IS EVIDENCE, NOT THE SOURCE
=======================================
The committed ASSY capture is numerically faithful to the sheet but lowercases the PFC
marks.  The FABS page-6 capture is demonstrably unfaithful (PL022 recorded as
71x12PL/320 where the sheet prints 68X10PL/175; PL027 recorded as 180x6PL where the
sheet prints 180X6FL; PL013's section, length and quantity are null).  Those FABS rows
carry no assembly_reference and are correctly excluded from A007 rather than repaired
by inference.  The byte-anchored tests below verify the pinned source documents; they
SKIP (never pass) when those external PDFs are absent.

WHAT THIS FILE DOES NOT PROVE
=============================
No geometry, frame, coordinate, hole dimension, contact, engineering approval or
fabrication readiness.  The six placement numbers used to exercise the binder are
explicit TEST FIXTURE values: the source corpus contains no A007 component coordinate.
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path

import pytest

os.environ.setdefault("SUPABASE_URL", "https://a007-schedule.test.supabase.co")
os.environ.setdefault("SUPABASE_SERVICE_ROLE_KEY", "a007-placeholder-not-a-credential")

from pypdf import PdfReader  # noqa: E402

from app.cad_engine.assembly_schedule import (  # noqa: E402
    ASSEMBLY_SCHEDULE_COMPLETE,
    ASSEMBLY_SCHEDULE_CONFLICTED,
    assembly_schedule,
)
from app.cad_engine.component_placements import (  # noqa: E402
    PLACEMENT_PROBLEM_ASSEMBLY_NOT_STATED,
    PLACEMENT_PROBLEM_EXPECTATION_UNKNOWN,
    PLACEMENT_PROBLEM_MEMBERSHIP_UNRESOLVED,
    PLACEMENT_PROBLEM_PROJECT_MISMATCH,
    PLACEMENT_PROBLEM_UNEXPECTED,
    AssemblyComponentPlacement,
    bind_component_placements_to_assembly,
    component_placement_problems,
)
from app.cad_engine.project_coordinate_frames import FRAME_STATE_CURRENT  # noqa: E402
from app.production_assembly_schedule import (  # noqa: E402
    NO_DECISIONS,
    assembly_schedule_for_project,
)
from tests.test_real_world_assembly_schedule_source import (  # noqa: E402
    ASSY,
    FABS,
    PROJECT,
    _pages,
    _project_store,
)

ASSEMBLY = "A007"

#: The eight source-stated rows, in sheet order, EXACTLY as the ASSY page-7 capture
#: records them.  The capture lowercases the three PSC marks; the PDF prints them
#: uppercase.  The mark case is not normalised here (see TestCaptureIsNotTheSource).
A007_ROWS = (
    ("006x", "200x75PFC", 7821, 1),
    ("032x", "200x75PFC", 2772, 1),
    ("035x", "200x75PFC", 2777, 1),
    ("PL013", "75x12FL", 200, 2),
    ("PL022", "68x10PL", 175, 2),
    ("PL026", "90x6FL", 247, 2),
    ("PL027", "180x6FL", 246, 1),
    ("PL038", "75x10FL", 200, 2),
)
#: 3 PSC x 1 + (PL013 2 + PL022 2 + PL026 2 + PL027 1 + PL038 2) = 12 pieces.
TOTAL_OCCURRENCES = 12

FRAME_ID = "FRAME-A007-TEST"
#: The placement numbers are TEST FIXTURE values, never source geometry.
CITATION = (
    "TEST FIXTURE — membership/occurrence proof only; no source coordinate exists "
    "for Sarsfield A007"
)

#: Byte identity of the externally held source documents.  The hash is the identity;
#: the path is only where the bytes were verified.  These are TEST anchors, not
#: production validation.
from tests.source_paths import sarsfield_candidates, sarsfield_source_dir

SOURCE_ROOT = sarsfield_source_dir() or sarsfield_candidates()[0]
ASSY_PDF = SOURCE_ROOT / "ASSY.pdf"
FABS_PDF = SOURCE_ROOT / "FABS.pdf"
ASSY_PDF_SHA256 = "ae5a9891062d1553b4157cc0c7f183886ff5ff386b838ad54de397a58ee93c14"
FABS_PDF_SHA256 = "cd301684f04c6f4b67d90c0571006e9759d4393f6eda65ec131bf3953b5beb7a"

needs_source_pdfs = pytest.mark.skipif(
    not (ASSY_PDF.is_file() and FABS_PDF.is_file()),
    reason=(
        f"the verified Sarsfield source PDFs are not present at {SOURCE_ROOT}; the "
        "byte-anchored source checks are SKIPPED, not passed"
    ),
)


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _page_text(path: Path, page_number: int) -> str:
    text = PdfReader(str(path)).pages[page_number - 1].extract_text() or ""
    return " ".join(text.split())


def _page(name: str, page_number: int) -> dict:
    return next(page for page in _pages(name) if page["page_number"] == page_number)


def _assy_schedule():
    """The A007 schedule from the recorded ASSY document alone."""
    store = _project_store(ASSY)
    return assembly_schedule_for_project(
        PROJECT, ASSEMBLY, repository=store, decisions=NO_DECISIONS)


def _project_schedule():
    """The REAL project-wide A007 schedule: ASSY + FABS, each its own drawing."""
    store = _project_store(ASSY, FABS)
    return assembly_schedule_for_project(
        PROJECT, ASSEMBLY, repository=store, decisions=NO_DECISIONS)


def _record(mark: str, kind: str, occurrence: int,
            *, assembly: str = ASSEMBLY, project: str = PROJECT,
            ) -> AssemblyComponentPlacement:
    return AssemblyComponentPlacement(
        project_id=project, assembly_id=assembly,
        component_id=f"{kind}:{mark}", component_kind=kind, component_mark=mark,
        occurrence=occurrence, decision_state="SUPPLIED",
        rationale="TEST FIXTURE — membership/occurrence proof, not a source transform",
        review_revision=1, reviewer="test-reviewer",
        frame_id=FRAME_ID, x_mm=0.0, y_mm=0.0, z_mm=0.0,
        rotation_x_deg=0.0, rotation_y_deg=0.0, rotation_z_deg=0.0,
        placement_provenance="HUMAN_SUPPLEMENTED",
        geometry_provenance="HUMAN_REVIEWED", source_citation=CITATION,
    )


def _records() -> tuple[AssemblyComponentPlacement, ...]:
    records = []
    for mark, _section, _length, quantity in A007_ROWS:
        kind = "PLATE" if mark.startswith("PL") else "MEMBER"
        for occurrence in range(1, quantity + 1):
            records.append(_record(mark, kind, occurrence))
    return tuple(records)


def _known(records) -> dict[str, str]:
    return {record.component_id: record.component_kind for record in records}


# ======================================================================================
# 1. THE ASSEMBLY SHEET STATES EXACTLY EIGHT ROWS.
# ======================================================================================
class TestTheAssemblySheetRepresentsA007:
    def test_the_document_scoped_schedule_is_complete_with_eight_rows(self):
        schedule = _assy_schedule()
        assert schedule.assembly_reference == ASSEMBLY
        assert schedule.state == ASSEMBLY_SCHEDULE_COMPLETE
        assert len(schedule.rows) == 8
        assert schedule.spelling_variants == ()
        assert schedule.untrustworthy == ()

    def test_every_row_is_the_source_stated_section_length_and_quantity(self):
        observed = {
            row.mark: (row.section, row.length_mm, row.quantity)
            for row in _assy_schedule().rows
        }
        assert observed == {
            mark: (section, length, quantity)
            for mark, section, length, quantity in A007_ROWS
        }

    def test_every_row_is_an_explicit_statement_from_a007_page_seven(self):
        for row in _assy_schedule().rows:
            assert row.membership_state == "EXPLICIT"
            assert row.placed is True
            assert len(row.statements) == 1
            assert "drawing 'A007' page 7" in row.statements[0]
            assert "assembly_reference 'A007'" in row.statements[0]

    def test_the_source_quantities_total_twelve_pieces(self):
        rows = _assy_schedule().rows
        assert sum(row.quantity for row in rows) == TOTAL_OCCURRENCES == 12
        assert [row.mark for row in rows if row.quantity == 2] == [
            "PL013", "PL022", "PL026", "PL038"]
        assert [row.mark for row in rows if row.quantity == 1] == [
            "006x", "032x", "035x", "PL027"]

    def test_a_fabs_only_composition_understates_a007_and_is_not_used(self):
        """Documented false-positive trap: FABS alone looks COMPLETE with four rows
        and PL038 quantity 1.  The project boundary reads every document precisely so
        this partial view cannot be mistaken for the assembly."""
        store = _project_store(FABS)
        schedule = assembly_schedule_for_project(
            PROJECT, ASSEMBLY, repository=store, decisions=NO_DECISIONS)
        assert schedule.state == ASSEMBLY_SCHEDULE_COMPLETE
        assert len(schedule.rows) == 4
        assert next(row for row in schedule.rows if row.mark == "PL038").quantity == 1


# ======================================================================================
# 2. THE REAL PROJECT-WIDE EVIDENCE IS CONFLICTED.
# ======================================================================================
class TestTheProjectWideEvidenceIsConflicted:
    def test_assy_plus_fabs_is_conflicted_with_eleven_rows(self):
        schedule = _project_schedule()
        assert schedule.state == ASSEMBLY_SCHEDULE_CONFLICTED
        assert len(schedule.rows) == 11

    def test_the_three_mark_case_collisions_are_reported_not_folded(self):
        schedule = _project_schedule()
        assert schedule.spelling_variants == (
            ("006x", "006X"), ("032x", "032X"), ("035x", "035X"))
        # Both spellings remain separate rows: identity is never widened by casefold.
        marks = set(schedule.marks)
        assert {"006x", "006X"} <= marks
        assert {"032x", "032X"} <= marks
        assert {"035x", "035X"} <= marks

    def test_pl038_quantity_is_recorded_as_a_conflict_and_not_settled(self):
        schedule = _project_schedule()
        row = next(row for row in schedule.rows if row.mark == "PL038")
        quantities = tuple(
            int(statement.split("quantity ")[1].split(",")[0])
            for statement in row.statements)
        assert quantities == (2, 1, 1)  # ASSY p7, FABS p26, FABS p29
        assert row.quantity == 2  # first statement in the pinned document order
        assert row.unresolved_conflicts == (
            "the statements disagree on quantity: 2, 1",)
        assert row.trustworthy is False
        assert schedule.untrustworthy == (row,)

    def test_the_null_assembly_reference_rows_are_excluded_not_inferred(self):
        """FABS p6's four plates state no A007 in their own row.  The allocation table
        is page context, not a per-row statement, so they contribute no A007 values."""
        schedule = _project_schedule()
        pl022 = next(row for row in schedule.rows if row.mark == "PL022")
        assert len(pl022.statements) == 1
        assert "drawing 'A007' page 7" in pl022.statements[0]
        assert all("page 6" not in statement for statement in pl022.statements)


# ======================================================================================
# 3. ALL TWELVE OCCURRENCES BIND — AND WRONG EVIDENCE IS REFUSED.
# ======================================================================================
class TestTheTwelveOccurrencesBind:
    def test_all_twelve_bind_with_the_source_quantities(self):
        records = _records()
        problems, expected = bind_component_placements_to_assembly(
            records, schedule=_assy_schedule(), known_components=_known(records))
        assert problems == ()
        assert expected == {
            "MEMBER:006x": 1, "MEMBER:032x": 1, "MEMBER:035x": 1,
            "PLATE:PL013": 2, "PLATE:PL022": 2, "PLATE:PL026": 2,
            "PLATE:PL027": 1, "PLATE:PL038": 2,
        }
        assert sum(expected.values()) == TOTAL_OCCURRENCES

    def test_the_projection_requires_every_occurrence(self):
        records = _records()
        _, expected = bind_component_placements_to_assembly(
            records, schedule=_assy_schedule(), known_components=_known(records))
        assert component_placement_problems(
            records, known_components=_known(records),
            current_frame_id=FRAME_ID, current_frame_state=FRAME_STATE_CURRENT,
            assembly_id=ASSEMBLY, expected_occurrences=expected,
            project_id=PROJECT) == ()

    def test_a_mark_the_assembly_does_not_state_is_refused(self):
        record = _record("PL052", "PLATE", 1)
        problems, _ = bind_component_placements_to_assembly(
            (record,), schedule=_assy_schedule(), known_components=_known((record,)))
        assert problems == (
            f"{PLACEMENT_PROBLEM_MEMBERSHIP_UNRESOLVED}:{ASSEMBLY}/PL052:MARK_NOT_STATED",)

    def test_an_occurrence_above_the_source_quantity_is_refused(self):
        record = _record("PL027", "PLATE", 2)  # PL027 is stated once
        problems, _ = bind_component_placements_to_assembly(
            (record,), schedule=_assy_schedule(), known_components=_known((record,)))
        assert any(problem.startswith(PLACEMENT_PROBLEM_UNEXPECTED) for problem in problems)

    def test_a_conflicted_source_quantity_is_refused_not_defaulted(self):
        records = _records()
        problems, expected = bind_component_placements_to_assembly(
            records, schedule=_project_schedule(), known_components=_known(records))
        assert f"{PLACEMENT_PROBLEM_EXPECTATION_UNKNOWN}:PLATE:PL038" in problems
        assert "PLATE:PL038" not in expected
        assert sum(expected.values()) == 10  # the two PL038 pieces are not defaulted
        assert "PLATE:PL013" in expected  # every uncontested row still binds

    def test_a_foreign_project_record_is_refused(self):
        record = _record("PL013", "PLATE", 1, project="SOME-OTHER-PROJECT")
        problems = component_placement_problems(
            (record,), known_components=_known((record,)),
            current_frame_id=FRAME_ID, current_frame_state=FRAME_STATE_CURRENT,
            assembly_id=ASSEMBLY, project_id=PROJECT)
        assert any(problem.startswith(PLACEMENT_PROBLEM_PROJECT_MISMATCH)
                   for problem in problems)

    def test_an_assembly_with_no_stated_members_is_refused(self):
        record = _record("PL013", "PLATE", 1)
        problems, expected = bind_component_placements_to_assembly(
            (record,), schedule=assembly_schedule(ASSEMBLY, ()),
            known_components=_known((record,)))
        assert problems == (f"{PLACEMENT_PROBLEM_ASSEMBLY_NOT_STATED}:{ASSEMBLY}",)
        assert expected == {}


# ======================================================================================
# 4. THE CAPTURE IS NOT THE SOURCE.
# ======================================================================================
class TestCaptureIsNotTheSource:
    def test_the_assy_capture_lowercases_the_printed_psc_marks(self):
        marks = {member["mark"] for member in _page(ASSY, 7)["raw_members"]}
        assert {"006x", "032x", "035x"} <= marks
        assert not ({"006X", "032X", "035X"} & marks)

    def test_the_fabs_page_six_capture_misreads_three_rows(self):
        members = {member["mark"]: member
                   for member in _page(FABS, 6)["raw_members"]}
        assert (members["PL022"]["section"], members["PL022"]["length_mm"]) == (
            "71x12PL", 320)
        assert members["PL027"]["section"] == "180x6PL"
        assert (members["PL013"]["section"], members["PL013"]["length_mm"],
                members["PL013"]["quantity"]) == (None, None, None)

    def test_the_misread_plate_rows_carry_no_assembly_reference(self):
        members = {member["mark"]: member
                   for member in _page(FABS, 6)["raw_members"]}
        for mark in ("PL013", "PL022", "PL026", "PL027"):
            assert members[mark]["assembly_reference"] is None


# ======================================================================================
# 5. BYTE-ANCHORED SOURCE VERIFICATION (external PDFs; explicit skip when absent).
# ======================================================================================
@needs_source_pdfs
class TestVerifiedSourceBytes:
    def test_the_source_documents_are_the_pinned_bytes(self):
        assert _sha256(ASSY_PDF) == ASSY_PDF_SHA256
        assert _sha256(FABS_PDF) == FABS_PDF_SHA256
        assert len(PdfReader(str(ASSY_PDF)).pages) == 7
        assert len(PdfReader(str(FABS_PDF)).pages) == 51

    def test_the_assembly_sheet_prints_a007_and_all_eight_rows(self):
        text = _page_text(ASSY_PDF, 7)
        assert "MARKED A007" in text
        for fragment in (
            "006X 200X75PFC 300+ 7821 1",
            "032X 200X75PFC 300+ 2772 1",
            "035X 200X75PFC 300+ 2777 1",
            "PL013 75X12FL 300+ 200 2",
            "PL022 68X10PL 300+ 175 2",
            "PL026 90X6FL 300+ 247 2",
            "PL027 180X6FL 300+ 246 1",
            "PL038 75X10FL 300+ 200 2",
        ):
            assert fragment in text, fragment

    def test_the_component_sheets_allocate_their_marks_to_a007(self):
        page6 = _page_text(FABS_PDF, 6)
        assert "A007 1 1 1" in page6
        assert "006X 200X75PFC 300+ 7821 1" in page6
        assert "PL022 68X10PL 300+ 175 2" in page6

        page26 = _page_text(FABS_PDF, 26)
        assert "A007 1 1 1" in page26
        assert "032X 200X75PFC 300+ 2772 1" in page26
        assert "PL038 75X10FL 300+ 200 1" in page26

        page29 = _page_text(FABS_PDF, 29)
        assert "A007 1 1 1" in page29
        assert "035X 200X75PFC 300+ 2777 1" in page29
        assert "PL038 75X10FL 300+ 200 1" in page29
