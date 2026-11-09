"""
STAGE 7L-N — THE A006 ASSEMBLY SCHEDULE, COMPOSED FROM THE RECORDED SOURCE EVIDENCE.

WHAT THIS FILE IS
=================
A proof that ONE REAL ASSEMBLY — A006, the assembly sheet of the Sarsfield package
(`tests/data/sarsfield_assy_page_extractions.json` page 6, drawing "A006") — can be traced from
its source evidence to a fabrication schedule, using only what already exists: the explicit-only
membership resolver (`app.cad_engine.assembly_membership`) and the material-list row
(`app.drawing_generator.material_list`).

THE TWO RESULTS THAT MATTER
===========================
1. **A006's schedule is CONFLICTED, and it says why.** Five of its six recorded marks are placed
   in the assembly explicitly. PL032 is placed in it by two source statements that disagree about
   its SECTION (`82x10FL` on the A006 sheet, `82x10PL` on the 054x sheet) while a third sheet
   states a DIFFERENT assembly (`1`). No code change can settle that — the schedule NAMES it
   instead of quietly including or dropping the member.
2. **Marks 041 and 043 produce an EMPTY schedule.** Nothing in any of the 83 recorded pages places
   either in A006, and this module does not infer membership from a shared page, a similar
   section, a nearby detail or a neighbouring mark.

WHAT THIS FILE DOES NOT PROVE
=============================
That A006 is fabrication-ready. A schedule is not a drawing: this assembly's drawing still needs a
reviewed connection — per-member attachments and a location — that no capture carries, and this
module deliberately manufactures none of it.
"""
from __future__ import annotations

import ast
import json
import os
from collections.abc import Mapping
from pathlib import Path

import pytest

# The application reads its environment at import; placeholders the same way every other
# fixture-driven Sarsfield test does, so nothing here needs a real configuration.
os.environ.setdefault("SUPABASE_URL", "https://stage7ln-schedule.test.supabase.co")
os.environ.setdefault("SUPABASE_SERVICE_ROLE_KEY", "stage7ln-placeholder-not-a-credential")

from app.cad_engine.assembly_membership import (  # noqa: E402
    ASSEMBLY_MEMBERSHIP_EXPLICIT,
    ASSEMBLY_MEMBERSHIP_UNRESOLVED,
    MEMBERSHIP_CONFLICTING_ASSEMBLY,
    MEMBERSHIP_EXPLICIT_STATEMENT,
)
from app.cad_engine.assembly_schedule import (  # noqa: E402
    ASSEMBLY_SCHEDULE_COMPLETE,
    ASSEMBLY_SCHEDULE_CONFLICTED,
    ASSEMBLY_SCHEDULE_EMPTY,
    AssemblySchedule,
    AssemblyScheduleRow,
    assembly_schedule,
)
from app.engineering_data.section_catalogue import CatalogueMatcher  # noqa: E402

REPO = Path(__file__).resolve().parents[1]
DATA = REPO / "tests" / "data"

#: The five Sarsfield captures — everything the sources say about this package, and the WHOLE
#: evidence base this schedule is allowed to read.
CAPTURE_FILES = (
    "sarsfield_assy_page_extractions.json",
    "sarsfield_fabs_page_extractions.json",
    "sarsfield_ga_page_extractions.json",
    "sarsfield_structural_page_extractions.json",
    "sarsfield_pfc_connection_page_extractions.json",
)

ASSEMBLY = "A006"


@pytest.fixture(scope="module")
def captures() -> tuple[dict, ...]:
    return tuple(page for name in CAPTURE_FILES
                 for page in json.loads((DATA / name).read_text()))


@pytest.fixture(scope="module")
def schedule(captures) -> AssemblySchedule:
    """The real A006 schedule, over every recorded page, with the LOCAL catalogue offered."""
    return assembly_schedule(ASSEMBLY, captures,
                             section_properties_for=CatalogueMatcher().match)


def _row(schedule: AssemblySchedule, mark: str) -> AssemblyScheduleRow:
    return next(row for row in schedule.rows if row.mark == mark)


def _page(members=(), *, page_number=1, drawing_number="X", connections=()) -> dict:
    return {"page_number": page_number, "drawing_number": drawing_number,
            "raw_members": list(members), "raw_connections": list(connections)}


def _member(mark, *, section=None, quantity=None, length_mm=None, assembly_reference=None) -> dict:
    return {"mark": mark, "section": section, "quantity": quantity, "length_mm": length_mm,
            "assembly_reference": assembly_reference}


# ======================================================================================
# A. THE REAL A006 SCHEDULE — read from the captures, and CONFLICTED.
# ======================================================================================
class TestTheRealA006Schedule:
    def test_the_schedule_is_conflicted_and_does_not_claim_otherwise(self, schedule):
        assert schedule.state == ASSEMBLY_SCHEDULE_CONFLICTED
        assert schedule.assembly_reference == ASSEMBLY

    def test_every_mark_the_sources_place_in_the_assembly_is_present(self, schedule):
        """Inclusion is the SOURCE's own statement — and `054x`/`054X` are two marks to this rule,
        because a mark spelled differently is a different mark."""
        assert set(schedule.marks) == {"054X", "055X", "CL006", "PL032", "PL052", "054x"}

    def test_the_rows_come_out_in_the_sources_own_schedule_order(self, schedule):
        """The assembly sheet's own material-list order, which is what a schedule should read."""
        assert schedule.marks[:5] == ("054X", "055X", "CL006", "PL032", "PL052")

    def test_the_four_uncontested_marks_are_explicitly_placed(self, schedule):
        for mark in ("054X", "055X", "CL006", "PL052"):
            row = _row(schedule, mark)
            assert row.membership_state == ASSEMBLY_MEMBERSHIP_EXPLICIT, mark
            assert row.membership_reason == MEMBERSHIP_EXPLICIT_STATEMENT, mark
            assert row.stated_assemblies == (ASSEMBLY,), mark
            assert row.trustworthy is True, mark

    def test_pl032_is_unresolved_and_the_reason_is_named(self, schedule):
        pl032 = _row(schedule, "PL032")
        assert pl032.membership_state == ASSEMBLY_MEMBERSHIP_UNRESOLVED
        assert pl032.membership_reason == MEMBERSHIP_CONFLICTING_ASSEMBLY
        assert pl032.trustworthy is False
        assert schedule.untrustworthy == (pl032,)

    def test_pl032s_own_statements_disagree_about_its_section(self, schedule):
        """The A006 sheet says `82x10FL`; the 054x sheet says `82x10PL`. The row reports the
        disagreement instead of choosing one, and the first statement in capture order is what
        the row carries — deterministic, and flagged."""
        pl032 = _row(schedule, "PL032")
        assert len(pl032.conflicts) == 1
        assert "section" in pl032.conflicts[0]
        assert "'82x10FL'" in pl032.conflicts[0] and "'82x10PL'" in pl032.conflicts[0]
        assert pl032.section == "82x10FL"

    def test_pl032s_third_statement_names_a_different_assembly(self, schedule):
        """The 046 sheet states `1`. It is NOT a statement about A006, so it is not one of the
        row's A006 statements — but it is visible in `stated_assemblies`, which is why the
        membership is unresolved rather than clean."""
        pl032 = _row(schedule, "PL032")
        assert pl032.stated_assemblies == (ASSEMBLY, "1")
        assert not any("drawing '046'" in statement for statement in pl032.statements)
        assert any("drawing 'A006'" in statement for statement in pl032.statements)
        assert any("drawing '054x'" in statement for statement in pl032.statements)

    def test_the_source_values_are_carried_verbatim(self, schedule):
        """Every number below is the capture's own — not a conversion, not a rounding, not this
        test's arithmetic."""
        assert [(_row(schedule, m).section, _row(schedule, m).length_mm, _row(schedule, m).quantity)
                for m in ("054X", "055X", "CL006", "PL032", "PL052")] == [
            ("250x90PFC", 8178, 1),
            ("230x75PFC", 8314, 1),
            ("75x5.0SHS", 150, 2),
            ("82x10FL", 218, 2),
            ("180x10FL", 180, 1),
        ]

    def test_no_total_mass_is_offered_while_rows_lack_a_weight(self, schedule):
        """Four of the six rows have no authorised unit weight, so a sum would be a number for
        something that is not this assembly. None is offered, and the row count says how many
        rows DO state one."""
        assert schedule.total_mass_kg is None
        assert sum(1 for row in schedule.rows if row.weight_stated) == 2
        assert "weights stated 2" in schedule.summary()

    def test_the_summary_counts_the_conflict(self, schedule):
        assert schedule.summary().startswith("A006 | 6 member(s) | CONFLICTED |")
        assert "trustworthy 5" in schedule.summary()


# ======================================================================================
# B. THE SCHEDULE ESTABLISHES NO MEMBERSHIP OF ITS OWN.
# ======================================================================================
class TestTheScheduleEstablishesNoMembership:
    @pytest.mark.parametrize("mark", ["041", "043"])
    def test_the_fabs_marks_produce_an_empty_schedule(self, captures, mark):
        """The known constraint, proved rather than asserted: nothing in any recorded page places
        041 or 043 in A006, so their schedule is EMPTY — not a guess, and not an error."""
        schedule = assembly_schedule(mark, captures)
        assert schedule.state == ASSEMBLY_SCHEDULE_EMPTY
        assert schedule.rows == ()
        assert schedule.marks == ()
        assert schedule.total_mass_kg is None

    def test_041_and_043_really_are_absent_from_a006(self, captures):
        """And the reason is the source's silence, not a filter this module applies."""
        a006 = assembly_schedule(ASSEMBLY, captures)
        assert "041" not in a006.marks and "043" not in a006.marks
        for page in captures:
            for member in page.get("raw_members") or []:
                if member.get("mark") in ("041", "043"):
                    assert member.get("assembly_reference") is None

    def test_an_assembly_nothing_names_is_empty(self, captures):
        assert assembly_schedule("A999", captures).state == ASSEMBLY_SCHEDULE_EMPTY

    def test_no_captures_at_all_is_empty_and_not_an_error(self):
        assert assembly_schedule(ASSEMBLY, ()).state == ASSEMBLY_SCHEDULE_EMPTY
        assert assembly_schedule(ASSEMBLY, None).state == ASSEMBLY_SCHEDULE_EMPTY

    def test_a_member_sharing_the_page_is_not_a_member_of_the_assembly(self):
        """Co-location establishes nothing. The second row carries no `assembly_reference`, so it
        is not scheduled even though it sits on the assembly's own sheet."""
        pages = (_page([
            _member("054X", section="250x90PFC", quantity=1, length_mm=8178,
                    assembly_reference="A006"),
            _member("999X", section="250x90PFC", quantity=1, length_mm=8178),
        ], page_number=6, drawing_number="A006"),)
        schedule = assembly_schedule("A006", pages)
        assert schedule.marks == ("054X",)

    def test_the_assemblys_own_mark_placed_on_a_ga_sheet_is_not_a_member_of_itself(self, captures):
        """A006 appears in the GA capture as a placed `assembly` mark with a grid reference. That
        placement says where the assembly sits — nothing about what it contains."""
        ga = json.loads((DATA / "sarsfield_ga_page_extractions.json").read_text())
        placed = [m for page in ga for m in (page.get("raw_members") or [])
                  if m.get("mark") == ASSEMBLY]
        assert placed, "the GA capture must actually place A006 for this proof to mean anything"
        assert all(m.get("assembly_reference") is None for m in placed)
        assert ASSEMBLY not in assembly_schedule(ASSEMBLY, captures).marks

    def test_a_similar_section_does_not_establish_membership(self):
        """041 is an 89x6.0SHS welded to plates; that resemblance to nothing in A006 is not
        evidence, and neither is any other resemblance."""
        pages = (_page([
            _member("041", section="89x6.0SHS", quantity=1, length_mm=2715),
            _member("054X", section="250x90PFC", quantity=1, length_mm=8178,
                    assembly_reference="A006"),
        ], page_number=6, drawing_number="A006"),)
        assert assembly_schedule("A006", pages).marks == ("054X",)

    def test_the_exact_mark_rule_is_not_widened_to_tidy_the_schedule(self, schedule):
        """`054x` (the 054x sheet's own spelling) and `054X` are separate rows, and the schedule
        does NOT merge them — it reports the spelling pair for a human to settle."""
        assert "054X" in schedule.marks and "054x" in schedule.marks
        assert schedule.spelling_variants == (("054X", "054x"),)
        assert _row(schedule, "054X").mark != _row(schedule, "054x").mark

    def test_a_mark_with_no_spelling_variant_reports_none(self):
        pages = (_page([_member("054X", section="250x90PFC", quantity=1, length_mm=8178,
                                assembly_reference="A006")]),)
        assert assembly_schedule("A006", pages).spelling_variants == ()

    def test_an_assembly_reference_that_is_not_a_string_is_refused(self):
        for bad in ("", "   ", None, 5):
            with pytest.raises(ValueError):
                assembly_schedule(bad, ())


# ======================================================================================
# C. A WEIGHT AND A GRADE ARE READ, NEVER INVENTED.
# ======================================================================================
class TestWeightsAndGradesAreNeverInvented:
    def test_no_catalogue_offered_means_no_weight_at_all(self, captures):
        schedule = assembly_schedule(ASSEMBLY, captures)
        assert all(row.unit_weight_kg_per_m is None for row in schedule.rows)
        assert all(row.total_weight_kg is None for row in schedule.rows)
        assert schedule.total_mass_kg is None

    def test_a_supplied_catalogue_row_is_the_only_weight_source(self, captures):
        """One A006 section is authorised locally (`250X90PFC`, 35.5 kg/m). Its two rows carry
        exactly that weight and its own length and quantity — and the other four carry none."""
        schedule = assembly_schedule(
            ASSEMBLY, captures,
            section_properties_for=lambda section: ({"weight_per_metre": 35.5}
                                                    if section == "250x90PFC" else None))
        authorised = _row(schedule, "054X")
        assert authorised.unit_weight_kg_per_m == 35.5
        assert authorised.total_weight_kg == pytest.approx(35.5 * 8.178)
        for mark in ("055X", "CL006", "PL032", "PL052"):
            assert _row(schedule, mark).total_weight_kg is None, mark

    def test_a_malformed_unit_weight_is_refused_rather_than_rendered(self, captures):
        """The material list's own rule, reached through this module: a weight that is present but
        not a positive finite number is a malformed catalogue row, not an absence."""
        with pytest.raises(ValueError):
            assembly_schedule(ASSEMBLY, captures,
                              section_properties_for=lambda section: {"weight_per_metre": -1})

    def test_a_grade_the_source_does_not_state_is_not_specified(self, captures):
        """The capture's member rows carry no grade at all, so a schedule built without one says
        so. Nothing here reads the connection's `material` field and spreads it over the members."""
        schedule = assembly_schedule(ASSEMBLY, captures)
        assert {row.grade for row in schedule.rows} == {"NOT SPECIFIED"}

    def test_a_grade_the_source_does_state_is_carried(self, captures):
        schedule = assembly_schedule(ASSEMBLY, captures, grade="300+")
        assert {row.grade for row in schedule.rows} == {"300+"}

    def test_a_total_is_offered_only_when_every_row_has_a_weight(self):
        """Two rows, both authorised: the assembly's mass is their sum. One unauthorised row and
        the total disappears — a partial sum is a number for something else."""
        rows = (_page([
            _member("A1", section="SC1", quantity=2, length_mm=1000, assembly_reference="A"),
            _member("A2", section="SC2", quantity=1, length_mm=2000, assembly_reference="A"),
        ]),)
        catalogue = {"SC1": {"weight_per_metre": 10.0}, "SC2": {"weight_per_metre": 5.0}}
        complete = assembly_schedule("A", rows, section_properties_for=catalogue.get)
        assert complete.state == ASSEMBLY_SCHEDULE_COMPLETE
        assert complete.total_mass_kg == pytest.approx(10.0 * 2 + 5.0 * 2)

        partial = assembly_schedule("A", rows,
                                    section_properties_for=lambda s: catalogue.get(s)
                                    if s == "SC1" else None)
        assert partial.total_mass_kg is None
        assert partial.state == ASSEMBLY_SCHEDULE_COMPLETE  # a missing weight is not a conflict

    def test_a_row_without_a_usable_length_cannot_be_trusted(self):
        """A row the source does not fully state is not print-ready, and says so rather than
        reaching the material list's refusals."""
        pages = (_page([_member("A1", section="SC1", quantity=1, length_mm=None,
                                assembly_reference="A")]),)
        schedule = assembly_schedule("A", pages)
        assert schedule.state == ASSEMBLY_SCHEDULE_CONFLICTED
        assert schedule.rows[0].scheduled is False
        assert schedule.rows[0].trustworthy is False


# ======================================================================================
# D. THE COMPOSITOR IS READ-ONLY, AND DETERMINISTIC.
# ======================================================================================
class TestTheCompositorIsReadOnly:
    def test_it_imports_no_store_and_calls_no_writer(self):
        """Checked over IMPORTS AND CALLS, not prose — the module names the capture table in a
        docstring precisely to say it is not written to."""
        import app.cad_engine.assembly_schedule as module

        tree = ast.parse(Path(module.__file__).read_text())
        imported: set[str] = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                imported.update(alias.name for alias in node.names)
            elif isinstance(node, ast.ImportFrom):
                imported.add(node.module or "")
        assert not any("engineering_data" in name for name in imported), (
            "the schedule reads captures handed to it; it has no store access")
        assert not any(name.startswith(("requests", "supabase", "anthropic"))
                       for name in imported)

        called = {node.func.id for node in ast.walk(tree)
                  if isinstance(node, ast.Call) and isinstance(node.func, ast.Name)}
        called |= {node.func.attr for node in ast.walk(tree)
                   if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)}
        for writer in ("open", "insert_members", "insert_connection", "save", "write_text",
                       "insert_page_extraction_captures"):
            assert writer not in called, f"the schedule must not write ({writer})"

    def test_the_same_captures_always_produce_the_same_schedule(self, captures):
        first = assembly_schedule(ASSEMBLY, captures)
        second = assembly_schedule(ASSEMBLY, captures)
        assert first == second

    def test_the_schedule_reads_only_the_pages_it_is_given(self, captures):
        """Handing it one document's pages must not see another's — the schedule is scoped by its
        evidence, so a caller cannot get A006's FABS corroboration by having it lying around."""
        assert assembly_schedule(ASSEMBLY, captures).rows
        assy_only = [page for page in captures if page.get("drawing_number") == ASSEMBLY]
        narrower = assembly_schedule(ASSEMBLY, assy_only)
        assert set(narrower.marks) == {"054X", "055X", "CL006", "PL032", "PL052"}
        assert "054x" not in narrower.marks


# ======================================================================================
# E. THE REAL PIPELINE THE SCHEDULE SITS IN IS UNTOUCHED.
# ======================================================================================
class TestTheExistingPipelineIsUntouched:
    def test_only_the_drawing_builder_and_the_read_boundary_reference_the_schedule(self):
        """7L-N added a compositor; 7L-O lets the MULTI-MEMBER drawing builder accept one as an
        optional, presentation-only input; 7L-P adds the READ BOUNDARY that composes one from a
        project's recorded pages (`app/production_assembly_schedule`). That is the whole
        boundary — asserted as an ALLOWLIST rather than as an absence, so a further referencing
        module is a decision somebody has to make rather than something that happens by itself."""
        import app.cad_engine.assembly_schedule as schedule_module

        app_dir = REPO / "app"
        itself = Path(schedule_module.__file__).resolve()
        referencing = sorted(str(path.relative_to(app_dir)) for path in app_dir.rglob("*.py")
                             if path.resolve() != itself
                             and "assembly_schedule" in path.read_text())
        assert referencing == ["cad_engine/project_workflow.py",
                               "drawing_generator/interface.py",
                               "drawing_generator/pdf_builder.py",
                               # 7L-U's recorder checks a membership decision against the SAME
                               # project-wide evidence the schedule is composed from.
                               "production_assembly_memberships.py",
                               "production_assembly_schedule.py",
                               "production_review_resolution.py"]

    def test_the_production_pipeline_neither_composes_nor_passes_a_schedule(self):
        """The drawing path can DRAW a schedule it is handed; nothing in the extraction pipeline
        builds one or forwards one, so no production route silently gains a schedule."""
        pipeline = (REPO / "app" / "pipeline.py").read_text()
        assert "assembly_schedule" not in pipeline
        assert "schedule" not in pipeline

    def test_the_membership_resolver_is_not_modified(self):
        """This module consumes the resolver's verdict; it does not get to change it."""
        import app.cad_engine.assembly_membership as membership

        source = Path(membership.__file__).read_text()
        assert "assembly_schedule" not in source
        assert "schedule" not in source.lower().replace("scheduled", "")
