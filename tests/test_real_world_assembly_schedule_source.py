"""
STAGE 7L-P/Q — WHERE A REVIEWED DRAWING SHEET GETS ITS ASSEMBLY SCHEDULE FROM.

WHAT THIS FILE IS
=================
The proof of the assembly schedule read boundary (`app.production_assembly_schedule`) and of the
seam that carries its result into the EXISTING reviewed dispatch path
(`resolve_project_connection(..., assembly_schedule=...)`).

THE DECISION THIS FILE PINS (7L-Q)
==================================
An assembly schedule is composed across ALL of a project's recorded source documents. 7L-P
composed through the per-project review read, which reconstructs ONE document and refuses a
project holding several — and an assembly's membership can be stated by its assembly sheet while
being CONTRADICTED by its fabrication sheets. A document-scoped read therefore saw a settled,
complete-looking schedule. A schedule composed from one document can be silently incomplete, which
is worse than no schedule.

WHAT THE BOUNDARY IS TYPED TO DISTINGUISH
=========================================
  * a SCHEDULE — returned, carrying `state` (COMPLETE / CONFLICTED / EMPTY) and each row's own
    membership state and reason;
  * UNAVAILABLE EVIDENCE — raised (`AssemblyEvidenceUnavailable`), never returned as an empty
    schedule. "The records state nothing about this assembly" and "these records could not be
    read" are different findings, and a reader that confused them would report a blind spot as a
    fact about the steel.

THE ASSEMBLY IS NAMED, NEVER DERIVED
====================================
`assembly_membership` establishes membership only when a source statement says so, and the reverse
question is answered by no source, no review package and no request field. A caller that cannot
name the assembly has no schedule to ask for — which is what fails closed here.
"""
from __future__ import annotations

import dataclasses
import inspect
import json
import os
from pathlib import Path
from types import SimpleNamespace

import pytest

os.environ.setdefault("SUPABASE_URL", "https://stage7lq-schedule.test.supabase.co")
os.environ.setdefault("SUPABASE_SERVICE_ROLE_KEY", "stage7lq-placeholder-not-a-credential")

from pypdf import PdfReader  # noqa: E402

import app.cad_engine.project_workflow as workflow_module  # noqa: E402
import app.drawing_generator.pdf_builder as pdf_builder  # noqa: E402
from app.accuracy.selby_sheet_005 import SOURCE_DOCUMENT_SHA256  # noqa: E402
from app.cad_engine.assembly_schedule import (  # noqa: E402
    ASSEMBLY_SCHEDULE_COMPLETE,
    ASSEMBLY_SCHEDULE_CONFLICTED,
    ASSEMBLY_SCHEDULE_EMPTY,
    assembly_schedule,
)
from app.cad_engine.drawing_dispatch import (  # noqa: E402
    OUTPUT_STATUS_BLOCKED_REVIEW,
    dispatch_fabrication_drawing,
)
from app.cad_engine.fabrication_output_gate import (  # noqa: E402
    evaluate_fabrication_output_gate,
)
from app.drawing_generator.errors import DrawingValidationError  # noqa: E402
from app.drawing_generator.interface import generate_fabrication_drawing_pdf  # noqa: E402
from app.production_assembly_schedule import (  # noqa: E402
    EVIDENCE_NO_RECORDED_READING,
    NO_DECISIONS,
    EVIDENCE_PROJECT_UNKNOWN,
    AssemblyEvidenceUnavailable,
    RecordedDocument,
    assembly_schedule_for_project,
    recorded_documents_for_project,
    recorded_pages_for_project,
)
from tests.test_automation_gate import _reviewed_package  # noqa: E402
from tests.test_fabrication_output_gate import _pipeline  # noqa: E402
from tests.test_project_extraction_intake import needs_real_capture  # noqa: E402
from tests.test_real_world_j23_page_extraction_capture import (  # noqa: E402
    _CaptureTable,
    _record,
)
from tests.test_real_world_j24a_revision_zero_producer import (  # noqa: E402
    _Persisted,
    _drawing,
    _drawing_set,
    _member_rows_for,
)
from tests.test_real_world_multi_member_connection import (  # noqa: E402
    JOURNEY_ANSWERS_BY_TASK_TYPE,
    JOURNEY_MEMBER_PLACEMENTS,
    JOURNEY_MEMBER_ROWS,
    JOURNEY_PACKAGE_ID,
    JOURNEY_PROJECT_ID,
    JOURNEY_SOURCE_DRAWING_ID,
    Page5SectionMatcher,
    _journey_reviewer_resolutions,
    _page5_capture,
    _page5_joint_decisions,
    _view_b_b_entry,
)

DATA = Path(__file__).resolve().parents[1] / "tests" / "data"

ASSY = "sarsfield_assy_page_extractions.json"
FABS = "sarsfield_fabs_page_extractions.json"
SARSFIELD_FILES = (
    ASSY, FABS,
    "sarsfield_ga_page_extractions.json",
    "sarsfield_structural_page_extractions.json",
    "sarsfield_pfc_connection_page_extractions.json",
)
ASSEMBLY = "A006"
PROJECT = "proj-7lq"


def _pages(name: str) -> list[dict]:
    return json.loads((DATA / name).read_text())


def _project_store(*capture_files, project=PROJECT, set_id="set-7lq"):
    """A project store recorded from real captures — ONE DRAWING PER DOCUMENT.

    One drawing per document is load-bearing, not tidiness: these documents carry the same page
    numbers, and the capture store holds one reading per (drawing, page). Recording them under a
    single drawing would keep one document's page 6 and drop the others' — evidence lost by the
    fixture rather than by anything under test.
    """
    table = _CaptureTable()
    drawings, pages = [], []
    for index, name in enumerate(capture_files, start=1):
        document_pages = _pages(name)
        drawing_id = f"drawing-{index}"
        _record(table, document_pages, run=f"run-{index}", drawing=drawing_id,
                drawing_set=set_id, project=project)
        drawings.append(_drawing(set_id, drawing_id, page_count=len(document_pages)))
        pages.extend(document_pages)
    store = _Persisted(
        drawing_sets=[_drawing_set(project, set_id, page_count=len(pages))],
        drawings=drawings, table=table, members=_member_rows_for(pages),
    )
    store.known_projects = (project,)
    return store


def _schedule(store, assembly=ASSEMBLY, **kwargs):
    """The project-wide schedule. `decisions` defaults to NO_DECISIONS so these tests state that
    no decisions were READ — 7L-V's wiring would otherwise go looking for them."""
    kwargs.setdefault("decisions", NO_DECISIONS)
    return assembly_schedule_for_project(store.known_projects[0], assembly,
                                         repository=store, **kwargs)


def _two_statement_store(*, first_reference, second_reference):
    """Two documents carrying the SAME page numbers and stating DIFFERENT assemblies for one
    mark, so the page-number collision is total and the only thing that can keep the statements
    apart is the drawing identity."""
    table = _CaptureTable()
    drawings = []
    for index, reference in enumerate([first_reference, second_reference], start=1):
        pages = [{"page_number": 1, "drawing_number": "D", "raw_connections": [],
                  "parse_failed": False,
                  "raw_members": [{"mark": "M1", "section": "S1", "quantity": 1,
                                   "length_mm": 1000, "assembly_reference": reference}]}]
        drawing_id = f"drawing-{index}"
        _record(table, pages, run=f"run-{index}", drawing=drawing_id, drawing_set="set-7lq",
                project=PROJECT)
        drawings.append(_drawing("set-7lq", drawing_id, page_count=1))
    store = _Persisted(drawing_sets=[_drawing_set(PROJECT, "set-7lq", page_count=1)],
                       drawings=drawings, table=table, members=())
    store.known_projects = (PROJECT,)
    return store


# ======================================================================================
# 1. SEPARATE DOCUMENTS STAY SEPARATE, HOWEVER THEIR PAGE NUMBERS FALL.
# ======================================================================================
class TestDocumentsDoNotCollapseIntoEachOther:
    def test_two_documents_sharing_a_page_number_both_still_count(self):
        """The sharpest form: both documents carry page 1 and name DIFFERENT assemblies for the
        same mark. A read keyed on page number would return one of them and call the question
        settled. Both statements survive, and the membership is CONFLICTING."""
        store = _two_statement_store(first_reference="A1", second_reference="A2")
        schedule = _schedule(store, assembly="A1")
        assert len(schedule.rows) == 1
        row = schedule.rows[0]
        # Both documents were read: one states A1, the other A2, and BOTH survive — which is what
        # makes the membership conflicting rather than settled by whichever page was read first.
        assert set(row.stated_assemblies) == {"A1", "A2"}
        assert row.membership_reason == "CONFLICTING_ASSEMBLY"
        # `statements` holds the statements about THIS assembly; the other document's is the
        # reason the row is unresolved, and it is visible above rather than silently dropped.
        assert len(row.statements) == 1 and "A1" in row.statements[0]

    def test_the_real_documents_are_all_read_and_none_is_lost(self):
        """83 pages across five documents, every one read — the total the raw fixtures carry,
        which a page-number-keyed read could not reach."""
        documents = recorded_documents_for_project(
            PROJECT, repository=_project_store(*SARSFIELD_FILES))
        assert len(documents) == 5
        assert sum(len(document.pages) for document in documents) == 83
        assert all(isinstance(document, RecordedDocument) for document in documents)
        assert len({document.drawing_id for document in documents}) == 5

    def test_the_same_page_number_in_two_documents_is_two_pages(self):
        """Page identity is per DOCUMENT. EVERY one of these five documents carries a page 1 —
        they are different drawings that happen to number their pages from 1 — and the read keeps
        all five rather than one page 1 standing for the project."""
        documents = recorded_documents_for_project(
            PROJECT, repository=_project_store(*SARSFIELD_FILES))
        page_ones = [document for document in documents
                     if any(page.get("page_number") == 1 for page in document.pages)]
        assert len(page_ones) == len(documents) == 5
        assert len({document.pages[0].get("page_number") for document in page_ones}) == 1

    def test_page_identity_is_not_merged_by_concatenation_either(self):
        pages = recorded_pages_for_project(PROJECT,
                                           repository=_project_store(*SARSFIELD_FILES))
        assert len(pages) == 83  # not 51, the count of DISTINCT page numbers


# ======================================================================================
# 2. A006'S CROSS-DOCUMENT CONFLICT IS VISIBLE THROUGH THE REAL BOUNDARY.
# ======================================================================================
class TestA006sConflictIsVisibleThroughTheBoundary:
    def test_the_project_wide_read_reports_a006_conflicted(self):
        """The stage's whole point. PL032's section is stated `82x10FL` on the assembly sheet and
        `82x10PL` on a fabrication sheet, and a third sheet names a different assembly. Composed
        across the project's documents, all of that is reported."""
        schedule = _schedule(_project_store(*SARSFIELD_FILES))
        assert schedule.state == ASSEMBLY_SCHEDULE_CONFLICTED

        pl032 = next(row for row in schedule.rows if row.mark == "PL032")
        assert pl032.membership_state == "UNRESOLVED"
        assert pl032.membership_reason == "CONFLICTING_ASSEMBLY"
        assert set(pl032.stated_assemblies) == {ASSEMBLY, "1"}
        assert pl032.section == "82x10FL"            # the first statement, never a winner
        assert "'82x10FL'" in pl032.conflicts[0] and "'82x10PL'" in pl032.conflicts[0]

    def test_the_assemblys_uncontested_members_are_still_explicit(self):
        schedule = _schedule(_project_store(*SARSFIELD_FILES))
        for mark in ("054X", "055X", "CL006", "PL052"):
            row = next(r for r in schedule.rows if r.mark == mark)
            assert row.membership_reason == "EXPLICIT_SOURCE_STATEMENT", mark
            assert row.trustworthy is True, mark

    def test_both_fabrication_sheet_statements_are_cited(self):
        """The citation names the DRAWING that made the statement, so the two are checkable
        against different sheets rather than against one."""
        pl032 = next(row for row in _schedule(_project_store(*SARSFIELD_FILES)).rows
                     if row.mark == "PL032")
        assert any("drawing 'A006'" in statement for statement in pl032.statements)
        assert any("drawing '054x'" in statement for statement in pl032.statements)

    def test_the_third_sheets_other_assembly_is_cited_as_a_contradiction(self):
        """FABS drawing 046 page 38 states PL032 under assembly "1". It is not an A006
        statement, so it stays out of `statements`; the contradiction it causes is now
        cited in full, so the "1" in stated_assemblies is checkable rather than merely
        counted."""
        pl032 = next(row for row in _schedule(_project_store(*SARSFIELD_FILES)).rows
                     if row.mark == "PL032")
        assert pl032.stated_assemblies == (ASSEMBLY, "1")
        assert pl032.contradicting_statements, "the 046 statement must be cited"
        assert all("drawing '046' page 38" in statement
                   for statement in pl032.contradicting_statements)
        assert not any("drawing '046'" in statement for statement in pl032.statements)

    def test_uncontested_rows_have_no_contradicting_statements(self):
        schedule = _schedule(_project_store(*SARSFIELD_FILES))
        for mark in ("054X", "055X", "CL006", "PL052"):
            row = next(r for r in schedule.rows if r.mark == mark)
            assert row.contradicting_statements == (), mark


# ======================================================================================
# 3. A SINGLE-DOCUMENT READ CANNOT FALSELY CERTIFY A COMPLETE ASSEMBLY.
# ======================================================================================
class TestASingleDocumentReadCannotCertify:
    def test_the_assembly_sheet_alone_looks_complete_and_the_boundary_does_not_return_that(self):
        """Reading ONLY the assembly sheet gives a settled five-member schedule. That is exactly
        the verdict 7L-Q exists to prevent the boundary from returning, so the two are compared
        directly: the boundary's answer differs from the single-document one."""
        single_document = assembly_schedule(ASSEMBLY, tuple(_pages(ASSY)))
        assert single_document.state == ASSEMBLY_SCHEDULE_COMPLETE
        assert "PL032" in single_document.marks
        assert not single_document.spelling_variants

        through_the_boundary = _schedule(_project_store(*SARSFIELD_FILES))
        assert through_the_boundary.state == ASSEMBLY_SCHEDULE_CONFLICTED
        assert through_the_boundary != single_document
        assert len(through_the_boundary.rows) > len(single_document.rows)

    def test_the_boundary_reads_every_document_the_project_has(self):
        """Not a filter, not a first match: a project with five recorded documents composes over
        five."""
        assert len(recorded_documents_for_project(
            PROJECT, repository=_project_store(*SARSFIELD_FILES))) == 5
        assert len(recorded_documents_for_project(
            PROJECT, repository=_project_store(ASSY))) == 1

    def test_a_schedule_is_composed_from_one_document_when_that_is_all_there_is(self):
        """The honest other half: a project that genuinely holds one document gets that document's
        answer, and the boundary says nothing it cannot know. It never claims to have read
        documents the project does not have."""
        schedule = _schedule(_project_store(ASSY))
        assert schedule.state == ASSEMBLY_SCHEDULE_COMPLETE
        assert len(recorded_documents_for_project(PROJECT,
                                                  repository=_project_store(ASSY))) == 1


# ======================================================================================
# 4. MISSING, UNREADABLE OR AMBIGUOUS EVIDENCE FAILS CLOSED.
# ======================================================================================
class TestEvidenceThatCannotBeReadIsRefusedNotEmptied:
    def test_an_unknown_project_is_unavailable_and_not_an_empty_assembly(self):
        with pytest.raises(AssemblyEvidenceUnavailable) as raised:
            assembly_schedule_for_project("no-such-project", ASSEMBLY,
                                          repository=_project_store(ASSY),
                                          decisions=NO_DECISIONS)
        assert raised.value.code == EVIDENCE_PROJECT_UNKNOWN
        assert raised.value.project_id == "no-such-project"

    def test_a_project_with_no_recorded_reading_is_unavailable(self):
        """A project that exists but has recorded nothing is not an assembly with no members.
        "The records state nothing" and "these records could not be read" are different."""
        store = _Persisted(drawing_sets=[_drawing_set(PROJECT, "set-7lq", page_count=1)],
                           drawings=[_drawing("set-7lq", "drawing-1", page_count=1)],
                           table=_CaptureTable(), members=())
        store.known_projects = (PROJECT,)
        with pytest.raises(AssemblyEvidenceUnavailable) as raised:
            assembly_schedule_for_project(PROJECT, ASSEMBLY, repository=store,
                                          decisions=NO_DECISIONS)
        assert raised.value.code == EVIDENCE_NO_RECORDED_READING

    def test_a_project_id_that_is_not_a_string_is_refused(self):
        for bad in ("", "   ", None, 5):
            with pytest.raises(ValueError):
                recorded_documents_for_project(bad, repository=_project_store(ASSY))

    def test_an_assembly_the_caller_cannot_name_is_refused(self):
        with pytest.raises(ValueError):
            _schedule(_project_store(ASSY), assembly="")

    def test_a_project_that_states_no_membership_is_EMPTY_not_unavailable(self):
        """The other side of the distinction: a project whose evidence IS readable and simply
        never places a mark in the assembly is EMPTY — a statement about the assembly."""
        selby = _project_store("selby_square_page_extractions.json", project="proj-selby",
                               set_id="set-selby")
        schedule = _schedule(selby)
        assert schedule.state == ASSEMBLY_SCHEDULE_EMPTY
        assert schedule.rows == ()

    def test_the_boundary_names_the_assembly_it_was_given_and_never_guesses_one(self):
        store = _project_store(ASSY)
        assert _schedule(store).rows
        assert _schedule(store, assembly="A999").state == ASSEMBLY_SCHEDULE_EMPTY


# ======================================================================================
# 5. 054X AND 054x STAY DISTINCT AND FLAGGED.
# ======================================================================================
class TestTheSpellingCollisionSurvives:
    def test_both_spellings_reach_the_schedule_as_separate_rows(self):
        schedule = _schedule(_project_store(*SARSFIELD_FILES))
        assert "054X" in schedule.marks and "054x" in schedule.marks
        assert schedule.marks.count("054X") == 1 and schedule.marks.count("054x") == 1
        assert schedule.spelling_variants == (("054X", "054x"),)

    def test_the_collision_is_reported_and_never_resolved(self):
        """The boundary reports the pair; it does not fold, pick or re-address either mark."""
        schedule = _schedule(_project_store(*SARSFIELD_FILES))
        x = next(row for row in schedule.rows if row.mark == "054X")
        lower = next(row for row in schedule.rows if row.mark == "054x")
        assert x.mark != lower.mark
        assert {x.section, lower.section} == {"250x90PFC"}

    def test_a_colliding_schedule_cannot_be_drawn(self):
        schedule = _schedule(_project_store(*SARSFIELD_FILES))
        stub = SimpleNamespace(members=tuple(SimpleNamespace(mark=m) for m in schedule.marks))
        with pytest.raises(DrawingValidationError, match="differ only by letter case"):
            pdf_builder._schedule_material_rows(stub, schedule)

    def test_a_conflicted_schedule_cannot_be_drawn_either(self):
        """Past the collision, the unsettled row is its own refusal — so an assembly whose
        membership is contradicted cannot reach a fabrication sheet by any route."""
        schedule = _schedule(_project_store(*SARSFIELD_FILES))
        assert schedule.untrustworthy
        with pytest.raises(DrawingValidationError):
            pdf_builder._schedule_material_rows(
                SimpleNamespace(members=tuple(SimpleNamespace(mark=m) for m in ["055X"])),
                schedule)


# ======================================================================================
# 6. THE SEAM — the schedule reaches the EXISTING reviewed dispatch path.
# ======================================================================================
def _resolved_workflow(tmp, *, assembly_schedule=None):
    """The genuine 7AV journey up to and including the reviewed resolution."""
    from app.cad_engine.exception_resolution import build_exception_resolution_package
    from app.cad_engine.project_automation import evaluate_project_for_automation
    from app.cad_engine.project_connection_review import create_project_connection_collection
    from app.cad_engine.project_extraction_intake import intake_page_extractions

    page5 = _page5_capture()
    marks = tuple(m["mark"] for m in page5["raw_members"])
    full_intake = intake_page_extractions(
        [page5], project_id=JOURNEY_PROJECT_ID, source_drawing_id=JOURNEY_SOURCE_DRAWING_ID,
        known_member_marks=marks, drawing_set_page_count=31,
        # The SERVER's recorded source identity. The reviewer's located-hole answer
        # declares this same pinned digest; without the server side the binding cannot
        # corroborate it and MUST refuse (HOLE_BINDING_SOURCE_SHA_UNAVAILABLE).
        source_document_sha256=SOURCE_DOCUMENT_SHA256,
    )
    scoped = create_project_connection_collection(
        [_view_b_b_entry(page5)], project_id=JOURNEY_PROJECT_ID,
        source_drawing_id=JOURNEY_SOURCE_DRAWING_ID, known_member_marks=marks,
        source_document_sha256=SOURCE_DOCUMENT_SHA256,
    )
    intake = dataclasses.replace(full_intake, collection=scoped)
    built = build_exception_resolution_package(
        evaluate_project_for_automation(scoped, intake=intake), scoped,
        member_rows=JOURNEY_MEMBER_ROWS)
    group = next(g for g in built.connection_tasks
                 if g.review_package_id == JOURNEY_PACKAGE_ID)
    workflow = workflow_module.start_project_workflow(
        scoped, intake=intake, member_rows=JOURNEY_MEMBER_ROWS,
        member_placements=JOURNEY_MEMBER_PLACEMENTS, section_matcher=Page5SectionMatcher(),
        plate_joint_reader=_page5_joint_decisions,
    )
    return workflow_module.resolve_project_connection(
        workflow, package_id=JOURNEY_PACKAGE_ID,
        resolutions=_journey_reviewer_resolutions(group), output_dir=tmp,
        assembly_schedule=assembly_schedule,
    )


def test_the_resolved_journey_carries_the_server_source_sha(tmp_path):
    """The fixture's collection states the SERVER's recorded digest, so the reviewer's
    located-hole answer can be corroborated instead of refused."""
    from app.cad_engine.exception_resolution import TASK_PROVIDE_HOLE_DIAMETER

    workflow = _resolved_workflow(tmp_path)
    assert workflow.collection.source_document_sha256 == SOURCE_DOCUMENT_SHA256
    group = next(
        group for group in workflow.exception_package.connection_tasks
        if group.review_package_id == JOURNEY_PACKAGE_ID)
    task = next(
        task for task in group.tasks
        if task.task_type == TASK_PROVIDE_HOLE_DIAMETER)
    binding = task.resolution.answer["source_binding"]
    assert binding["document_sha256"].lower() == SOURCE_DOCUMENT_SHA256


def test_the_hole_binding_still_refuses_missing_and_mismatched_server_sha():
    """The fixture fix does not weaken the fail-closed source-identity contract."""
    from app.cad_engine.exception_resolution import TASK_PROVIDE_HOLE_DIAMETER
    from app.cad_engine.hole_feature_binding import (
        HOLE_BINDING_PAGE_MISMATCH,
        HOLE_BINDING_SOURCE_SHA_MISMATCH,
        HOLE_BINDING_SOURCE_SHA_UNAVAILABLE,
        binding_from_answer,
        binding_reasons,
    )

    answer = JOURNEY_ANSWERS_BY_TASK_TYPE[TASK_PROVIDE_HOLE_DIAMETER]
    binding = binding_from_answer(answer)
    recorded = dict(
        feature_quantity=2, feature_diameter_mm=18.0,
        feature_centres=((96.0, 31.0), (236.0, 31.0)),
        recorded_drawing_id=JOURNEY_SOURCE_DRAWING_ID,
        recorded_page=5, recorded_detail_reference="VIEW B-B",
        recorded_drawing_number="005", recorded_revision="A",
        plate_along_length_mm=298.0, plate_along_width_mm=160.0,
    )
    assert HOLE_BINDING_SOURCE_SHA_UNAVAILABLE in binding_reasons(
        binding, server_document_sha256=None, **recorded)
    assert HOLE_BINDING_SOURCE_SHA_MISMATCH in binding_reasons(
        binding, server_document_sha256="0" * 64, **recorded)
    reasons = binding_reasons(
        binding, server_document_sha256=SOURCE_DOCUMENT_SHA256,
        **{**recorded, "recorded_page": 6})
    assert HOLE_BINDING_PAGE_MISMATCH in reasons
    assert HOLE_BINDING_SOURCE_SHA_UNAVAILABLE not in reasons


def _complete_schedule_for(assembly):
    page = {"page_number": 1, "drawing_number": "SYN", "raw_connections": [],
            "raw_members": [{"mark": m.mark, "section": "310UB40", "quantity": 1,
                             "length_mm": 5017, "assembly_reference": "SYN"}
                            for m in assembly.members]}
    return assembly_schedule("SYN", (page,))


def _connection_record(workflow):
    return workflow.connection_records[0]


def _pdf_text(path: Path) -> str:
    return "\n".join(page.extract_text() or "" for page in PdfReader(str(path)).pages)


@needs_real_capture
class TestTheSeamCarriesTheScheduleToTheSheet:
    def test_a_supplied_schedule_is_drawn_on_the_reviewed_sheet(self, tmp_path):
        workflow = _resolved_workflow(tmp_path)
        assembly = _connection_record(workflow).pipeline.reviewed_assembly
        resolved = _resolved_workflow(tmp_path / "with",
                                      assembly_schedule=_complete_schedule_for(assembly))
        text = _pdf_text(Path(resolved.generated_files[0]))
        assert "SHOP MATERIAL LIST" in text
        for member in assembly.members:
            assert member.mark in text, member.mark
        for needle in ("MEMBER A", "MEMBER B", "MEMBER C", "MEMBER D"):
            assert needle in text, needle

    def test_the_seam_is_absent_by_default_and_changes_nothing(self, tmp_path):
        without = _resolved_workflow(tmp_path)
        text = _pdf_text(Path(without.generated_files[0]))
        assert "SHOP MATERIAL LIST" not in text
        assert "MEMBER A" in text

    def test_an_unsettled_schedule_never_reaches_the_sheet(self, tmp_path):
        workflow = _resolved_workflow(tmp_path)
        assembly = _connection_record(workflow).pipeline.reviewed_assembly
        conflicted = assembly_schedule("SYN", (
            {"page_number": 1, "drawing_number": "SYN", "raw_connections": [],
             "raw_members": [{"mark": m.mark, "section": "310UB40", "quantity": 1,
                              "length_mm": 5017, "assembly_reference": "SYN"}
                             for m in assembly.members]},
            {"page_number": 2, "drawing_number": "SYN-2", "raw_connections": [],
             "raw_members": [{"mark": assembly.members[0].mark, "section": "310UB40",
                              "quantity": 2, "length_mm": 5017,
                              "assembly_reference": "SYN"}]},
        ))
        assert conflicted.state == ASSEMBLY_SCHEDULE_CONFLICTED
        _resolved_workflow(tmp_path / "conflicted", assembly_schedule=conflicted)
        for produced in Path(tmp_path / "conflicted").glob("*.pdf"):
            assert "SHOP MATERIAL LIST" not in _pdf_text(produced)


# ======================================================================================
# 7. AVAILABILITY BYPASSES NO GATE, AND THE SINGLE-MEMBER PATH IS UNCHANGED.
# ======================================================================================
class TestAvailabilityBypassesNoGate:
    def test_a_schedule_cannot_unblock_a_review_dispatch(self, tmp_path):
        pipeline = _pipeline(_reviewed_package(holes=None))
        gate = evaluate_fabrication_output_gate(pipeline)
        assert gate.decision != "AUTO"  # the fixture's own precondition

        schedule = _schedule(_project_store(ASSY))
        assert schedule.state == ASSEMBLY_SCHEDULE_COMPLETE  # a genuinely settled schedule

        out_dir = tmp_path / "blocked"
        result = dispatch_fabrication_drawing(
            gate, pipeline, out_dir, pdf_kwargs={"schedule": schedule})

        assert result.output_status == OUTPUT_STATUS_BLOCKED_REVIEW
        assert result.generated_files == ()
        assert not out_dir.exists()

    def test_the_workflow_does_not_require_a_schedule(self):
        parameters = inspect.signature(
            workflow_module.resolve_project_connection).parameters
        assert parameters["assembly_schedule"].default is None
        assert parameters["assembly_schedule"].kind == inspect.Parameter.KEYWORD_ONLY

    def test_the_single_member_entries_take_no_schedule(self):
        for function in (pdf_builder.build_pdf, pdf_builder.build_connection_pdf,
                         generate_fabrication_drawing_pdf):
            assert "schedule" not in inspect.signature(function).parameters, function.__name__

    def test_the_boundary_is_read_only(self):
        import ast

        import app.production_assembly_schedule as module

        tree = ast.parse(Path(module.__file__).read_text())
        imported: set[str] = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                imported.update(alias.name for alias in node.names)
            elif isinstance(node, ast.ImportFrom):
                imported.add(node.module or "")
        assert "app.engineering_data" in imported                     # the store, for reads
        assert "app.engineering_data.page_extraction_capture" in imported
        assert "from app.engineering_data import repository" in Path(module.__file__).read_text()
        assert not any(name.startswith(("requests", "supabase", "anthropic"))
                       for name in imported)
        called = {node.func.id for node in ast.walk(tree)
                  if isinstance(node, ast.Call) and isinstance(node.func, ast.Name)}
        called |= {node.func.attr for node in ast.walk(tree)
                   if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)}
        for writer in ("insert_members", "insert_connection", "insert_page_extraction_captures",
                       "open", "write_text", "upload_page_image"):
            assert writer not in called, f"the boundary must not write ({writer})"
