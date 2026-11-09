"""
STAGE 7L-V — THE DECISIONS A PROJECT RECORDED, AND THE SCHEDULE IT COMPOSES.

WHAT THIS FILE IS
=================
The proof that the project-wide assembly boundary LOADS a project's approved decisions and hands
them to the composer — so the reviewed resolution route and every other caller compose from the
same evidence AND the same decisions, rather than the route reading them and some other path not.

WHAT WAS MISSING BEFORE THIS STAGE
==================================
7L-T and 7L-U gave each decision a record and a route, and the composer could APPLY them — but
nothing READ them at composition time. A project could record all three and the schedule would
still report the conflicts, because `assembly_schedule_for_project` never asked.

THE RULE, STATED ONCE
=====================
Only an APPROVED decision is loaded, only a decision that RESOLVES places a value, and the read is
BY PROJECT — so cross-project exclusion is the query's own `eq("project_id", …)` rather than a
filter applied afterwards. A store that is not present reads as no decisions, which leaves every
conflict standing: a project with an unapplied migration is one nobody has settled anything about,
never one whose decisions are assumed.
"""
from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

os.environ.setdefault("SUPABASE_URL", "https://stage7lv-wiring.test.supabase.co")
os.environ.setdefault("SUPABASE_SERVICE_ROLE_KEY", "stage7lv-placeholder-not-a-credential")

import app.production_assembly_schedule as boundary  # noqa: E402
from app.cad_engine.assembly_schedule import (  # noqa: E402
    ASSEMBLY_SCHEDULE_COMPLETE,
    ASSEMBLY_SCHEDULE_CONFLICTED,
)
from app.cad_engine.drawing_dispatch import (  # noqa: E402
    OUTPUT_STATUS_BLOCKED_REVIEW,
    dispatch_fabrication_drawing,
)
from app.cad_engine.fabrication_output_gate import (  # noqa: E402
    evaluate_fabrication_output_gate,
)
from app.production_assembly_schedule import (  # noqa: E402
    NO_DECISIONS,
    approved_decisions_for_project,
    assembly_schedule_for_project,
)
from tests.test_automation_gate import _reviewed_package  # noqa: E402
from tests.test_fabrication_output_gate import _pipeline  # noqa: E402
from tests.test_real_world_assembly_schedule_source import (  # noqa: E402
    ASSEMBLY,
    PROJECT,
    SARSFIELD_FILES,
    _pages,
    _project_store,
)

DATA = Path(__file__).resolve().parents[1] / "tests" / "data"


# --------------------------------------------------------------------------------------
# Stored rows, in the SHAPE the three repositories return, keyed by project — which is what
# makes a cross-project decision unreachable rather than merely filtered out.
# --------------------------------------------------------------------------------------
_SECTION_ROW = {
    "member_mark": "PL032", "drawing_token": "82X10PL", "decision_kind": "RESOLVED_DOCUMENT",
    "rationale": "read from the sheet's own material list", "review_revision": 0, "reviewer": "r",
    "resolved_section_name": "82X10PL", "evidence_document_id": "doc-fabs", "evidence_page": 44,
}
_IDENTITY_ROW = {
    "candidate_marks": ["054X", "054x"], "canonical_mark": "054X",
    "decision_kind": "RESOLVED_DOCUMENT", "rationale": "the sheet prints 054X",
    "review_revision": 0, "reviewer": "r", "evidence_document_id": "doc-fabs",
    "evidence_page": 44,
}
_MEMBERSHIP_ROW = {
    "member_mark": "PL032", "captured_references": ["A006", "1"],
    "approved_assembly_reference": "A006", "decision_kind": "RESOLVED_DOCUMENT",
    "rationale": "the allocation table names A006", "review_revision": 0, "reviewer": "r",
    "evidence_document_id": "doc-fabs", "evidence_page": 44,
}


def _readers(by_project):
    """Three readers over a plain {project: {kind: rows}} store.

    Intersecting the stored rows with a project is exactly what the real readers do in SQL
    (`eq("project_id", …)`), which is the exclusion under test — a reader that filtered AFTER
    reading would be a different, weaker thing.
    """
    def make(kind):
        def read(project_id, *, client=None):
            return tuple(by_project.get(project_id, {}).get(kind, ()))
        return read

    return {"sections": make("sections"), "identities": make("identities"),
            "memberships": make("memberships")}


def _all_three(project=PROJECT):
    return {project: {"sections": (_SECTION_ROW,), "identities": (_IDENTITY_ROW,),
                      "memberships": (_MEMBERSHIP_ROW,)}}


def _schedule(by_project, *, assembly=ASSEMBLY, store=None):
    return assembly_schedule_for_project(
        PROJECT, assembly, repository=store if store is not None else _project_store(*SARSFIELD_FILES),
        decision_readers=_readers(by_project))


# ======================================================================================
# 1. THE THREE APPROVED DECISIONS COMPOSE A006 THROUGH THE REAL BOUNDARY.
# ======================================================================================
class TestTheRealBoundaryAppliesTheDecisions:
    def test_the_three_decisions_make_a006_complete(self):
        schedule = _schedule(_all_three())
        assert schedule.state == ASSEMBLY_SCHEDULE_COMPLETE
        assert schedule.spelling_variants == ()
        assert schedule.untrustworthy == ()
        assert schedule.marks == ("054X", "055X", "CL006", "PL032", "PL052")

    def test_the_boundary_loads_them_itself_when_the_caller_does_not_supply_any(self):
        """The composition path is the SAME one the reviewed route calls: it loads what the
        project recorded rather than requiring every caller to remember to."""
        schedule = _schedule(_all_three())
        assert schedule.state == ASSEMBLY_SCHEDULE_COMPLETE

    def test_the_approved_values_are_exposed_BESIDE_the_captured_ones(self):
        schedule = _schedule(_all_three())
        pl032 = next(r for r in schedule.rows if r.mark == "PL032")
        assert pl032.section == "82x10FL"                      # what the capture recorded
        assert pl032.approved_section == "82X10PL"             # what a human approved, beside it
        assert pl032.section_provenance == "HUMAN_REVIEWED"
        assert pl032.membership_reason == "CONFLICTING_ASSEMBLY"
        assert set(pl032.stated_assemblies) == {"A006", "1"}
        assert pl032.approved_membership == "A006"
        assert pl032.membership_provenance == "HUMAN_REVIEWED"
        merged = next(r for r in schedule.rows if r.mark == "054X")
        assert set(merged.drawing_tokens) == {"054X", "054x"}
        assert merged.identity_provenance == "HUMAN_REVIEWED"

    def test_nothing_about_a_project_nobody_decided_is_changed(self):
        assert _schedule({}).state == ASSEMBLY_SCHEDULE_CONFLICTED


# ======================================================================================
# 2. EACH DECISION ALONE IS INSUFFICIENT WHILE THE OTHER CONFLICTS REMAIN.
# ======================================================================================
class TestEachDecisionAloneIsInsufficient:
    @pytest.mark.parametrize("kind", ["sections", "identities", "memberships"])
    def test_one_decision_alone_leaves_the_assembly_conflicted(self, kind):
        schedule = _schedule({PROJECT: {kind: _all_three()[PROJECT][kind]}})
        assert schedule.state == ASSEMBLY_SCHEDULE_CONFLICTED

    @pytest.mark.parametrize("missing", ["sections", "identities", "memberships"])
    def test_two_of_three_still_leaves_it_conflicted(self, missing):
        stored = {k: v for k, v in _all_three()[PROJECT].items() if k != missing}
        assert _schedule({PROJECT: stored}).state == ASSEMBLY_SCHEDULE_CONFLICTED


# ======================================================================================
# 3. ANOTHER PROJECT'S DECISIONS CANNOT REACH THIS ONE.
# ======================================================================================
class TestCrossProjectDecisionsAreExcluded:
    def test_a_decision_recorded_under_another_project_is_never_loaded(self):
        foreign = {"someone-elses-project": _all_three()[PROJECT]}
        assert approved_decisions_for_project(PROJECT, readers=_readers(foreign)).empty
        assert _schedule(foreign).state == ASSEMBLY_SCHEDULE_CONFLICTED

    def test_this_projects_own_decisions_still_apply_alongside_a_foreign_one(self):
        mixed = _all_three()
        mixed["someone-elses-project"] = {"sections": (_SECTION_ROW,),
                                          "identities": (), "memberships": ()}
        schedule = _schedule(mixed)
        assert schedule.state == ASSEMBLY_SCHEDULE_COMPLETE
        pl032 = next(r for r in schedule.rows if r.mark == "PL032")
        assert pl032.approved_section == "82X10PL"

    def test_the_read_is_scoped_by_project_and_the_loader_states_that(self):
        """The exclusion is the QUERY's, not a filter afterwards — asserted over the module's own
        source, because that is the claim that would rot silently if the read ever widened."""
        source = Path(boundary.__file__).read_text()
        assert "member_section_decisions_for_project" in source
        assert "member_mark_identity_decisions_for_project" in source
        assert "member_assembly_membership_decisions_for_project" in source
        # …and the boundary passes the project through rather than reading everything.
        assert "read(project_id, client=client)" in source


# ======================================================================================
# 4. UNRESOLVED, REJECTED, CONFLICTING OR INVALID DECISIONS SETTLE NOTHING.
# ======================================================================================
class TestDecisionsThatResolveNothing:
    @pytest.mark.parametrize("kind,column", [("sections", "resolved_section_name"),
                                             ("identities", "canonical_mark"),
                                             ("memberships", "approved_assembly_reference")])
    def test_an_unresolved_decision_resolves_nothing(self, kind, column):
        """It IS loaded — the composer has to see it to let it supersede — but it places no value,
        so the conflict it was recorded against still stands."""
        row = dict(_all_three()[PROJECT][kind][0])
        row.update({"decision_kind": "UNRESOLVED", column: None,
                    "evidence_document_id": None, "evidence_page": None})
        loaded = approved_decisions_for_project(PROJECT,
                                                readers=_readers({PROJECT: {kind: (row,)}}))
        assert not getattr(loaded, kind)[0].resolved        # loaded, and resolving nothing
        assert _schedule({PROJECT: {kind: (row,)}}).state == ASSEMBLY_SCHEDULE_CONFLICTED

    def test_a_later_unresolved_decision_takes_back_an_earlier_approval(self):
        """A reviewer who later records "I could not settle this" supersedes their own earlier
        answer — the LATEST decision governs, whether or not it resolves."""
        superseded = dict(_SECTION_ROW)
        superseded.update({"decision_kind": "UNRESOLVED", "resolved_section_name": None,
                           "evidence_document_id": None, "evidence_page": None,
                           "review_revision": 1})
        stored = {PROJECT: {"sections": (_SECTION_ROW, superseded),
                            "identities": (_IDENTITY_ROW,), "memberships": (_MEMBERSHIP_ROW,)}}
        schedule = _schedule(stored)
        pl032 = next(r for r in schedule.rows if r.mark == "PL032")
        assert pl032.approved_section is None
        assert schedule.state == ASSEMBLY_SCHEDULE_CONFLICTED

    def test_two_approvals_of_different_assemblies_settle_nothing(self):
        first = dict(_MEMBERSHIP_ROW)
        second = dict(first)
        second.update({"approved_assembly_reference": "1", "decision_kind": "RESOLVED_HUMAN",
                       "evidence_document_id": None, "evidence_page": None})
        stored = {PROJECT: {"sections": (_SECTION_ROW,), "identities": (_IDENTITY_ROW,),
                            "memberships": (first, second)}}
        schedule = _schedule(stored)
        pl032 = next(r for r in schedule.rows if r.mark == "PL032")
        assert pl032.approved_membership is None
        assert schedule.state == ASSEMBLY_SCHEDULE_CONFLICTED

    def test_a_row_that_does_not_hold_together_fails_the_composition(self):
        """A malformed stored record is REFUSED, never filled in and never ignored: a schedule
        composed from decisions it could not read would be a schedule nobody authorised."""
        broken = dict(_IDENTITY_ROW)
        broken["canonical_mark"] = "054Y"          # not one of the candidates
        with pytest.raises(ValueError, match="never a new one"):
            approved_decisions_for_project(PROJECT,
                                           readers=_readers({PROJECT: {"identities": (broken,)}}))

    def test_a_store_that_is_not_there_reads_as_no_decisions(self):
        """An unapplied migration leaves every conflict standing. It is never read as assent."""
        assert approved_decisions_for_project(PROJECT, readers=_readers({})).empty
        assert _schedule({}).state == ASSEMBLY_SCHEDULE_CONFLICTED

    def test_the_explicit_no_decisions_state_is_not_the_same_as_a_read(self):
        """`NO_DECISIONS` states "none were read". It is what a caller passes when it already
        knows, and it is why the loader takes a `decisions` override at all."""
        assert NO_DECISIONS.empty
        schedule = assembly_schedule_for_project(
            PROJECT, ASSEMBLY, repository=_project_store(*SARSFIELD_FILES),
            decisions=NO_DECISIONS)
        assert schedule.state == ASSEMBLY_SCHEDULE_CONFLICTED


# ======================================================================================
# 5 & 6. THE GATES AND THE SINGLE-MEMBER PATH ARE UNTOUCHED.
# ======================================================================================
class TestTheGatesAreUntouched:
    def test_a_complete_schedule_cannot_unblock_a_review_dispatch(self, tmp_path):
        pipeline = _pipeline(_reviewed_package(holes=None))
        gate = evaluate_fabrication_output_gate(pipeline)
        assert gate.decision != "AUTO"  # the fixture's own precondition

        schedule = _schedule(_all_three())
        assert schedule.state == ASSEMBLY_SCHEDULE_COMPLETE
        out_dir = tmp_path / "blocked"
        result = dispatch_fabrication_drawing(gate, pipeline, out_dir,
                                              pdf_kwargs={"schedule": schedule})
        assert result.output_status == OUTPUT_STATUS_BLOCKED_REVIEW
        assert result.generated_files == ()
        assert not out_dir.exists()

    def test_an_unresolved_schedule_is_still_refused_by_the_builder(self):
        import app.drawing_generator.pdf_builder as pdf_builder
        from app.drawing_generator.errors import DrawingValidationError
        from types import SimpleNamespace

        schedule = _schedule({})
        stub = SimpleNamespace(members=tuple(SimpleNamespace(mark=m) for m in schedule.marks))
        with pytest.raises(DrawingValidationError):
            pdf_builder._schedule_material_rows(stub, schedule)

    def test_the_single_member_entries_take_no_schedule(self):
        import inspect

        import app.drawing_generator.pdf_builder as pdf_builder
        from app.drawing_generator.interface import generate_fabrication_drawing_pdf

        for function in (pdf_builder.build_pdf, pdf_builder.build_connection_pdf,
                         generate_fabrication_drawing_pdf):
            assert "schedule" not in inspect.signature(function).parameters, function.__name__

    def test_the_schedule_parameters_are_all_optional_and_default_to_none(self):
        import inspect

        parameters = inspect.signature(boundary.assembly_schedule_for_project).parameters
        assert parameters["decisions"].default is None
        assert parameters["decision_readers"].default is None
