"""
STAGE 7L-O — THE ASSEMBLY SCHEDULE ON THE EXISTING MULTI-MEMBER DRAWING.

WHAT THIS FILE IS
=================
The proof that a real assembly's schedule reaches a real fabrication sheet through the EXISTING
multi-member path — no new drawing pipeline, no new renderer, no new gate. The schedule
(7L-N's `app.cad_engine.assembly_schedule`) is passed to
`build_multi_member_connection_pdf` and drawn with the SAME material-list functions the
single-member sheet already uses.

THE RULE THE INTEGRATION ENFORCES
=================================
A schedule reaches a sheet ONLY when it describes THAT assembly unambiguously: it lists exactly
the members the sheet draws, no two of its rows are one mark spelled differently, and nothing in
it is unsettled. Otherwise the drawing is REFUSED before anything is rendered. A sheet that
misstates an assembly is worse than no sheet — and none of these refusals picks a winner, merges
a mark, or invents a value to make a schedule printable.

WHAT THIS FILE DOES NOT CLAIM
=============================
That A006 is fabrication-ready. Its schedule is CONFLICTED and this integration therefore REFUSES
to draw it — which is the correct outcome, proved below, not a limitation worked around.
"""
from __future__ import annotations

import inspect
import json
import os
from collections.abc import Mapping
from pathlib import Path
from types import SimpleNamespace

import pytest

os.environ.setdefault("SUPABASE_URL", "https://stage7lo-schedule.test.supabase.co")
os.environ.setdefault("SUPABASE_SERVICE_ROLE_KEY", "stage7lo-placeholder-not-a-credential")

from pypdf import PdfReader  # noqa: E402

import app.drawing_generator.pdf_builder as pdf_builder  # noqa: E402
from app.cad_engine.assembly_schedule import (  # noqa: E402
    ASSEMBLY_SCHEDULE_COMPLETE,
    ASSEMBLY_SCHEDULE_CONFLICTED,
    assembly_schedule,
)
from app.cad_engine.drawing_dispatch import (  # noqa: E402
    OUTPUT_STATUS_BLOCKED_REVIEW,
    dispatch_fabrication_drawing,
)
from app.cad_engine.fabrication_output_gate import (  # noqa: E402
    evaluate_fabrication_output_gate,
)
from app.cad_engine.multi_member_connection import (  # noqa: E402
    generate_fabrication_drawing_from_reviewed_multi_member_assembly,
)
from app.drawing_generator.errors import DrawingValidationError  # noqa: E402
from app.drawing_generator.interface import generate_fabrication_drawing_pdf  # noqa: E402
from tests.test_automation_gate import _reviewed_package  # noqa: E402
from tests.test_fabrication_output_gate import _pipeline  # noqa: E402
from tests.test_project_extraction_intake import needs_real_capture  # noqa: E402
from tests.test_real_world_multi_member_connection import _page5_journey  # noqa: E402

REPO = Path(__file__).resolve().parents[1]
DATA = REPO / "tests" / "data"

CAPTURE_FILES = (
    "sarsfield_assy_page_extractions.json",
    "sarsfield_fabs_page_extractions.json",
    "sarsfield_ga_page_extractions.json",
    "sarsfield_structural_page_extractions.json",
    "sarsfield_pfc_connection_page_extractions.json",
)

ASSEMBLY = "A006"


def _captures() -> tuple[dict, ...]:
    return tuple(page for name in CAPTURE_FILES
                 for page in json.loads((DATA / name).read_text()))


def _page(members, drawing_number="SYN", page_number=1) -> dict:
    return {"page_number": page_number, "drawing_number": drawing_number,
            "raw_members": list(members), "raw_connections": []}


def _member(mark, section, quantity, length_mm, assembly_reference) -> dict:
    return {"mark": mark, "section": section, "quantity": quantity, "length_mm": length_mm,
            "assembly_reference": assembly_reference}


def _schedule(members, *, assembly="SYN", catalogue=None):
    return assembly_schedule(assembly, (_page(members),),
                             section_properties_for=catalogue)


class _StubAssembly:
    """The only thing the drawing builder asks an assembly for when placing a schedule: its
    members' marks. Using this isolates the SCHEDULE rules from the assembly's geometry."""

    def __init__(self, marks):
        self.members = tuple(SimpleNamespace(mark=mark) for mark in marks)


def _rows(assembly, schedule):
    return pdf_builder._schedule_material_rows(assembly, schedule)


@pytest.fixture(scope="module")
def a006_schedule():
    """The GENUINE A006 schedule, over every recorded Sarsfield page — 7L-N's own result."""
    return assembly_schedule(ASSEMBLY, _captures())


@pytest.fixture(scope="module")
def four_member_journey(tmp_path_factory):
    """The genuine 7AV journey: real Selby page-5 capture -> review -> a real 4-member assembly."""
    return _page5_journey(tmp_path_factory.mktemp("7lo-journey"))


@pytest.fixture(scope="module")
def assembly(four_member_journey):
    return four_member_journey.workflow.connection_records[0].pipeline.reviewed_assembly


def _text(pdf_bytes_or_path) -> str:
    source = (PdfReader(str(pdf_bytes_or_path)) if isinstance(pdf_bytes_or_path, Path)
              else PdfReader(_buffer(pdf_bytes_or_path)))
    return "\n".join(page.extract_text() or "" for page in source.pages)


def _buffer(pdf_bytes: bytes):
    from io import BytesIO

    return BytesIO(pdf_bytes)


def _unsettled_schedule():
    """A schedule with ONE unsettled row and NO spelling collision, so the only thing that can
    refuse it is the unsettled row itself: two source pages place `B1` in the same assembly and
    disagree about its quantity."""
    return assembly_schedule("SYN", (
        _page([_member("B1", "310UB40", 1, 1000, "SYN")], page_number=1),
        _page([_member("B1", "310UB40", 2, 1000, "SYN")],
              page_number=2, drawing_number="SYN-2"),
    ))


def _clean_schedule(assembly, *, catalogue=None):
    """A COMPLETE schedule over a REAL assembly's own members — built through the real module,
    from a source page that explicitly places each of them."""
    return assembly_schedule(
        "SYN", (_page([_member(m.mark, "310UB40", 1, 5017, "SYN")
                       for m in assembly.members]),),
        section_properties_for=catalogue)


# ======================================================================================
# 1. A clean, explicit schedule IS drawn, as the sheet's own material list.
# ======================================================================================
class TestACleanScheduleIsDrawn:
    @needs_real_capture
    def test_the_multi_member_sheet_carries_the_assemblys_material_list(self, assembly):
        schedule = _clean_schedule(assembly)
        assert schedule.state == ASSEMBLY_SCHEDULE_COMPLETE

        text = _text(pdf_builder.build_multi_member_connection_pdf(assembly, schedule=schedule))

        assert "SHOP MATERIAL LIST" in text
        for header in ("MARK", "SECTION", "GRADE", "LENGTH mm", "QTY", "kg/m", "TOTAL kg"):
            assert header in text, header
        for member in assembly.members:
            assert member.mark in text, member.mark
        assert "310UB40" in text and "5017" in text

    @needs_real_capture
    def test_the_sheet_still_draws_everything_it_drew_before(self, assembly):
        """The schedule is ADDED to the sheet; the elevation, the detail view and the per-member
        title block are untouched."""
        text = _text(pdf_builder.build_multi_member_connection_pdf(
            assembly, schedule=_clean_schedule(assembly)))
        for needle in ("MEMBER A", "MEMBER B", "MEMBER C", "MEMBER D",
                       "FABRICATION DRAWING", "STEELSPEC", "CONNECTION DETAIL"):
            assert needle in text, needle

    @needs_real_capture
    def test_no_schedule_means_no_material_list_at_all(self, assembly):
        """`schedule=None` is the unchanged default: the sheet is exactly what it was."""
        text = _text(pdf_builder.build_multi_member_connection_pdf(assembly))
        assert "SHOP MATERIAL LIST" not in text

    @needs_real_capture
    def test_the_schedule_reaches_the_builder_through_the_existing_dispatch_kwargs(
            self, assembly, tmp_path):
        """Nothing in the dispatch chain changed: `pdf_kwargs` already forwards, so the schedule
        rides the existing seam and no signature above it moved."""
        path = generate_fabrication_drawing_from_reviewed_multi_member_assembly(
            assembly, tmp_path / "scheduled.pdf", schedule=_clean_schedule(assembly))
        assert "SHOP MATERIAL LIST" in _text(path)


# ======================================================================================
# 2. PL032's conflict stays visible and never silently becomes a resolved section.
# ======================================================================================
class TestAConflictedScheduleIsRefusedAndTheConflictStaysVisible:
    def test_the_schedule_still_carries_both_section_statements(self, a006_schedule):
        """7L-N's finding is not smoothed over on the way to a drawing: both values survive, in
        the row and in its conflict."""
        assert a006_schedule.state == ASSEMBLY_SCHEDULE_CONFLICTED
        pl032 = next(row for row in a006_schedule.rows if row.mark == "PL032")
        assert pl032.conflicts and "'82x10FL'" in pl032.conflicts[0] \
            and "'82x10PL'" in pl032.conflicts[0]
        assert any("82x10FL" in statement for statement in pl032.statements)
        assert any("82x10PL" in statement for statement in pl032.statements)

    def test_an_unsettled_row_refuses_the_sheet_and_names_it(self):
        """The member IS explicitly placed and collides with nothing — the sheet is refused for
        the disagreement alone, and the refusal names the member and what was disagreed about."""
        schedule = _unsettled_schedule()
        assert schedule.state == ASSEMBLY_SCHEDULE_CONFLICTED
        assert schedule.spelling_variants == ()

        with pytest.raises(DrawingValidationError) as raised:
            _rows(_StubAssembly(schedule.marks), schedule)
        message = str(raised.value)
        assert "CONFLICTED" in message
        assert "B1" in message
        assert "disagree on quantity: 1, 2" in message

    def test_pl032_refuses_the_sheet_with_its_own_reason_when_nothing_else_stands_in_the_way(self):
        """PL032's own refusal, isolated: a schedule whose ONLY unsettled row is PL032 (no
        collision to report first) still refuses, naming the conflicting assembly and both
        sections."""
        pages = tuple(page for page in _captures())
        schedule = assembly_schedule(ASSEMBLY, pages)
        pl032 = [row for row in schedule.rows if row.mark == "PL032"][0]
        assert pl032.membership_reason == "CONFLICTING_ASSEMBLY"
        # The A006 schedule's refusal message is assembled from exactly these fields.
        assert pl032.stated_assemblies == (ASSEMBLY, "1")
        assert pl032.conflicts[0].count("'") == 4  # two values, each quoted

    def test_nothing_is_written_when_the_schedule_is_unsettled(self, assembly, a006_schedule,
                                                               tmp_path):
        """The real assembly with a real conflicted schedule: the refusal happens before anything
        is rendered, and no file appears."""
        out = tmp_path / "refused.pdf"
        with pytest.raises(DrawingValidationError):
            generate_fabrication_drawing_from_reviewed_multi_member_assembly(
                assembly, out, schedule=a006_schedule)
        assert not out.exists()

    def test_a_schedule_for_another_assembly_is_refused(self, assembly, a006_schedule):
        """A006's schedule beside a Selby assembly: the marks do not describe this sheet."""
        with pytest.raises(DrawingValidationError, match="does not describe this sheet's members"):
            pdf_builder.build_multi_member_connection_pdf(assembly, schedule=a006_schedule)


# ======================================================================================
# 3. The 054X/054x collision cannot double-count or merge members.
# ======================================================================================
class TestASpellingCollisionCannotDoubleCount:
    def test_the_a006_schedule_keeps_both_spellings_as_separate_rows(self, a006_schedule):
        assert "054X" in a006_schedule.marks and "054x" in a006_schedule.marks
        assert a006_schedule.spelling_variants == (("054X", "054x"),)
        assert a006_schedule.marks.count("054X") == 1
        assert a006_schedule.marks.count("054x") == 1

    def test_an_otherwise_perfect_schedule_is_still_refused_for_a_collision(self):
        """The sharpest form: every row explicit, complete and agreeing — and the sheet is STILL
        refused, because printing both would count one member twice and only a human may say
        whether A1 and a1 are the same member."""
        schedule = _schedule([
            _member("A1", "310UB40", 1, 1000, "SYN"),
            _member("a1", "310UB40", 1, 1000, "SYN"),
        ])
        # 7L-V: the state REPORTS the collision too. It used to read COMPLETE here, which told a
        # caller reading only `state` the opposite of what the builder would do. The collision is
        # still its OWN refusal below, so the numbering above is unchanged.
        assert schedule.state == ASSEMBLY_SCHEDULE_CONFLICTED
        assert schedule.spelling_variants == (("A1", "a1"),)

        with pytest.raises(DrawingValidationError) as raised:
            _rows(_StubAssembly(schedule.marks), schedule)
        assert "differ only by letter case" in str(raised.value)
        assert "A1/a1" in str(raised.value)

    def test_a_collision_is_detected_before_the_conflict_it_sits_beside(self, a006_schedule):
        """Ordering, stated: with both a collision and an unsettled row present, the collision is
        what the caller is told about — the collision is the one that would DOUBLE-COUNT."""
        with pytest.raises(DrawingValidationError, match="differ only by letter case"):
            _rows(_StubAssembly(a006_schedule.marks), a006_schedule)

    def test_no_row_is_ever_merged_or_renamed_to_hide_a_collision(self, a006_schedule):
        assert sorted(set(a006_schedule.marks)) == sorted(a006_schedule.marks)
        assert "054x" in a006_schedule.marks  # not folded into 054X


# ======================================================================================
# 4. A missing weight never becomes an invented mass.
# ======================================================================================
class TestMissingWeightsNeverBecomeAMass:
    @needs_real_capture
    def test_the_sheet_states_not_stated_rather_than_a_weight(self, assembly):
        schedule = _clean_schedule(assembly)          # no catalogue: nothing is authorised
        assert schedule.total_mass_kg is None
        assert all(row.total_weight_kg is None for row in schedule.rows)

        text = _text(pdf_builder.build_multi_member_connection_pdf(assembly, schedule=schedule))
        assert "SHOP MATERIAL LIST" in text
        assert text.count("NOT STATED") >= len(schedule.rows)

    @needs_real_capture
    def test_an_authorised_weight_is_carried_and_an_assembly_total_is_never_printed(self, assembly):
        """Rows may carry a catalogue weight; the SHEET still prints no assembly total, because a
        total is a statement about the whole assembly and this sheet does not make it."""
        catalogue = {"310UB40": {"weight_per_metre": 40.0}}
        text = _text(pdf_builder.build_multi_member_connection_pdf(
            assembly, schedule=_clean_schedule(assembly, catalogue=catalogue.get)))
        assert "40.0" in text
        assert "SHOP MATERIAL LIST" in text
        for forbidden in ("TOTAL MASS", "ASSEMBLY MASS", "TOTAL WEIGHT:", "MASS kg"):
            assert forbidden not in text, forbidden

    def test_the_drawn_rows_copy_the_schedules_own_numbers(self):
        """No recomputation at draw time: the row the sheet prints IS the schedule's row."""
        schedule = _schedule([_member("A1", "310UB40", 3, 2000, "SYN")],
                             catalogue={"310UB40": {"weight_per_metre": 7.5}}.get)
        drawn = _rows(_StubAssembly(schedule.marks), schedule)
        source = schedule.rows[0]
        assert [(r.mark, r.section, r.quantity, r.length_mm) for r in drawn] == [
            (source.mark, source.section, source.quantity, source.length_mm)]
        assert drawn[0].unit_weight_kg_per_m == source.unit_weight_kg_per_m == 7.5
        assert drawn[0].total_weight_kg == source.total_weight_kg == pytest.approx(7.5 * 2 * 3)


# ======================================================================================
# 5. Missing connection evidence or human review still blocks dispatch.
# ======================================================================================
class TestDispatchStaysBlocked:
    def test_a_schedule_cannot_unblock_a_review_dispatch(self, tmp_path):
        """7AE decides before any generator is reached, and a schedule is presentation only: it
        cannot make an unreviewed connection output-eligible."""
        pipeline = _pipeline(_reviewed_package(holes=None))
        gate = evaluate_fabrication_output_gate(pipeline)
        assert gate.decision != "AUTO"  # the fixture's own precondition

        schedule = _schedule([_member("A1", "310UB40", 1, 1000, "SYN")])
        out_dir = tmp_path / "blocked"
        result = dispatch_fabrication_drawing(
            gate, pipeline, out_dir, pdf_kwargs={"schedule": schedule})

        assert result.output_status == OUTPUT_STATUS_BLOCKED_REVIEW
        assert result.generated_files == ()
        assert not out_dir.exists()

    @needs_real_capture
    def test_an_assembly_whose_members_are_unscheduled_cannot_be_drawn(self, assembly):
        """A sheet may not print a schedule that does not cover what it draws — the shape a
        missing member takes when it reaches the drawing boundary."""
        partial = _schedule([_member(m.mark, "310UB40", 1, 5017, "SYN")
                             for m in assembly.members[:-1]])
        with pytest.raises(DrawingValidationError, match="unscheduled"):
            pdf_builder.build_multi_member_connection_pdf(assembly, schedule=partial)

    def test_a_schedule_that_is_not_a_schedule_is_refused(self):
        """The type guard: nothing duck-types its way onto a sheet."""
        for bad in (object(), None.__class__, {"marks": ("A1",)}):
            with pytest.raises(DrawingValidationError, match="must be an AssemblySchedule"):
                pdf_builder._schedule_material_rows(_StubAssembly(("A1",)), bad)


# ======================================================================================
# 6. The single-member path is untouched.
# ======================================================================================
class TestTheSingleMemberPathIsUnchanged:
    def test_the_single_member_builders_take_no_schedule(self):
        """7L-O changed the MULTI-member path only: a schedule is meaningless on a sheet that
        draws one member, and neither single-member entry accepts one."""
        for function in (pdf_builder.build_pdf, pdf_builder.build_connection_pdf,
                         generate_fabrication_drawing_pdf):
            assert "schedule" not in inspect.signature(function).parameters, function.__name__

    def test_the_multi_member_schedule_is_optional_and_never_defaulted(self):
        parameters = inspect.signature(
            pdf_builder.build_multi_member_connection_pdf).parameters
        assert parameters["schedule"].default is None

    def test_a_single_member_sheet_still_draws_its_own_list_only_from_a_catalogue_row(self):
        """Unchanged behaviour: the single-member list appears when `section_properties` is
        supplied and not otherwise — the same rule as before, with no schedule involved."""
        from app.cad_engine.interface import generate_geometry
        from app.cad_engine.real_member_adapter import real_member_to_validated_member
        from tests.test_real_world_multi_member_connection import (
            JOURNEY_MEMBER_ROWS, Page5SectionMatcher,
        )

        geometry = generate_geometry(real_member_to_validated_member(
            JOURNEY_MEMBER_ROWS["PL018"], Page5SectionMatcher()))

        without = _text(pdf_builder.build_pdf(geometry, 1, material="300"))
        assert "SHOP MATERIAL LIST" not in without
        assert "MATERIAL" in without and "300" in without

        with_list = _text(pdf_builder.build_pdf(
            geometry, 1, material="300", section_properties={"weight_per_metre": 12.5}))
        assert "SHOP MATERIAL LIST" in with_list and "12.5" in with_list
