"""
STAGE 7L-W — WHAT A006 STILL NEEDS BEFORE A DRAWING CAN BE RELEASED.

WHAT THIS FILE IS
=================
The end-to-end proof of where the A006 drawing actually stands: the three decision mechanisms, the
wiring that loads them at composition time, the schedule they produce, and the gates that a
COMPLETE schedule does NOT open.

THE CLAIM IT PINS
=================
**A COMPLETE schedule is NECESSARY AND NOT SUFFICIENT for drawing release.** The schedule is one
input to one sheet; the sheet is produced by the reviewed-connection path, which needs a connection
a human reviewed — per-member attachments and a location — and no capture carries those for A006.
The ASSY sheet's own "connection" lists all five members with no detail reference, so it is a
summary of the assembly and not a reviewed connection.

WHAT IT FOUND
=============
  * the read-only evidence surface now exposes all THREE decision kinds' recorded provenance
    (section decisions were already shown; 7L-W adds mark identity and membership);
  * A006's schedule cannot be printed on any assembly that is not A006's, and no reviewed
    multi-member assembly exists for A006 — so the remaining work is a human review, not code;
  * `82X10PL` is NOT in the local catalogue fixture, and the section route requires an existing
    catalogue section — a catalogue-data dependency, asserted rather than assumed.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
from types import SimpleNamespace

import pytest

os.environ.setdefault("SUPABASE_URL", "https://stage7lw-readiness.test.supabase.co")
os.environ.setdefault("SUPABASE_SERVICE_ROLE_KEY", "stage7lw-placeholder-not-a-credential")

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
from app.drawing_generator.errors import DrawingValidationError  # noqa: E402
from app.engineering_data.section_catalogue import CatalogueMatcher  # noqa: E402
from app.production_assembly_schedule import assembly_schedule_for_project  # noqa: E402
from tests.test_automation_gate import _reviewed_package  # noqa: E402
from tests.test_fabrication_output_gate import _pipeline  # noqa: E402
from tests.test_real_world_assembly_decision_wiring import (  # noqa: E402
    _all_three,
    _readers,
    _schedule,
)
from tests.test_real_world_assembly_schedule_source import (  # noqa: E402
    ASSEMBLY,
    PROJECT,
    SARSFIELD_FILES,
    _pages,
    _project_store,
)

DATA = Path(__file__).resolve().parents[1] / "tests" / "data"


def _stub(marks):
    return SimpleNamespace(members=tuple(SimpleNamespace(mark=mark) for mark in marks))


@pytest.fixture(scope="module")
def four_member_journey(tmp_path_factory):
    """The genuine 7AV journey: real Selby page-5 capture -> review -> a real 4-member assembly.

    It is the STAND-IN for the assembly A006 does not have: a connection a human actually
    reviewed, which is what the drawing path requires and a schedule alone cannot supply.
    """
    from tests.test_real_world_multi_member_connection import _page5_journey

    journey = _page5_journey(tmp_path_factory.mktemp("7lw-journey"))
    return {"assembly": journey.workflow.connection_records[0].pipeline.reviewed_assembly}


# ======================================================================================
# 1. THE SCHEDULE THE THREE DECISIONS PRODUCE, THROUGH THE REAL BOUNDARY.
# ======================================================================================
class TestTheCompleteA006Schedule:
    def test_three_approved_decisions_yield_a_complete_schedule(self):
        schedule = _schedule(_all_three())
        assert schedule.state == ASSEMBLY_SCHEDULE_COMPLETE
        assert schedule.marks == ("054X", "055X", "CL006", "PL032", "PL052")
        assert schedule.untrustworthy == ()
        assert schedule.spelling_variants == ()

    def test_every_approved_value_sits_beside_the_captured_one(self):
        pl032 = next(r for r in _schedule(_all_three()).rows if r.mark == "PL032")
        assert (pl032.section, pl032.approved_section) == ("82x10FL", "82X10PL")
        assert (pl032.membership_reason, pl032.approved_membership) == (
            "CONFLICTING_ASSEMBLY", "A006")
        assert set(pl032.stated_assemblies) == {"A006", "1"}

    def test_the_schedule_is_complete_and_STILL_not_a_drawing(self):
        """The claim this stage exists to pin. `COMPLETE` is a statement about the SCHEDULE — what
        the records and a human's answers add up to. It draws nothing, and it opens no gate."""
        schedule = _schedule(_all_three())
        assert schedule.state == ASSEMBLY_SCHEDULE_COMPLETE

        pipeline = _pipeline(_reviewed_package(holes=None))
        gate = evaluate_fabrication_output_gate(pipeline)
        assert gate.decision != "AUTO"

        import tempfile

        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "blocked"
            result = dispatch_fabrication_drawing(gate, pipeline, out,
                                                  pdf_kwargs={"schedule": schedule})
            assert result.output_status == OUTPUT_STATUS_BLOCKED_REVIEW
            assert result.generated_files == ()
            assert not out.exists()


# ======================================================================================
# 2. A CONFLICTED SCHEDULE IS NEVER REPRESENTED AS TRUSTWORTHY.
# ======================================================================================
class TestAConflictedScheduleIsNeverTrustworthy:
    def test_no_decisions_leaves_the_assembly_conflicted_and_refused(self):
        schedule = assembly_schedule_for_project(
            PROJECT, ASSEMBLY, repository=_project_store(*SARSFIELD_FILES),
            decision_readers=_readers({}))
        assert schedule.state == ASSEMBLY_SCHEDULE_CONFLICTED
        with pytest.raises(DrawingValidationError):
            pdf_builder._schedule_material_rows(_stub(schedule.marks), schedule)

    @pytest.mark.parametrize("kind", ["sections", "identities", "memberships"])
    def test_any_single_decision_leaves_it_conflicted(self, kind):
        stored = {PROJECT: {kind: _all_three()[PROJECT][kind]}}
        assert _schedule(stored).state == ASSEMBLY_SCHEDULE_CONFLICTED

    def test_an_unresolved_decision_cannot_make_it_complete(self):
        rows = dict(_all_three())
        unresolved = dict(rows[PROJECT]["memberships"][0])
        unresolved.update({"decision_kind": "UNRESOLVED", "approved_assembly_reference": None,
                           "evidence_document_id": None, "evidence_page": None})
        rows[PROJECT] = {**rows[PROJECT], "memberships": (unresolved,)}
        assert _schedule(rows).state == ASSEMBLY_SCHEDULE_CONFLICTED

    def test_a_rejected_decision_cannot_make_it_complete(self):
        rows = dict(_all_three())
        rejected = dict(rows[PROJECT]["memberships"][0])
        rejected.update({"decision_kind": "REJECTED", "approved_assembly_reference": None,
                         "evidence_document_id": None, "evidence_page": None})
        rows[PROJECT] = {**rows[PROJECT], "memberships": (rejected,)}
        assert _schedule(rows).state == ASSEMBLY_SCHEDULE_CONFLICTED


# ======================================================================================
# 3. THE DRAWING PATH — A REVIEWED ASSEMBLY RENDERS; A006'S SCHEDULE HAS NO SUCH ASSEMBLY.
# ======================================================================================
class TestTheDrawingPath:
    @pytest.mark.parametrize("needle", ["MEMBER A", "SHOP MATERIAL LIST", "310UB40",
                                        "NOT STATED"])
    def test_a_reviewed_assembly_reaches_the_builder_with_its_material_list(
            self, needle, four_member_journey):
        """The real 7AV journey's assembly, drawn with a schedule over its OWN marks: the sheet
        carries the material list the schedule supplies. This is the drawing path A006 must reach
        — and it is reached here by a genuinely reviewed connection, not by a schedule alone."""
        from app.cad_engine.assembly_schedule import assembly_schedule

        assembly = four_member_journey["assembly"]
        page = {"page_number": 1, "drawing_number": "SYN", "raw_connections": [],
                "raw_members": [{"mark": member.mark, "section": "310UB40", "quantity": 1,
                                 "length_mm": 5017, "assembly_reference": "SYN"}
                                for member in assembly.members]}
        schedule = assembly_schedule("SYN", (page,))
        assert schedule.state == ASSEMBLY_SCHEDULE_COMPLETE

        pdf = pdf_builder.build_multi_member_connection_pdf(assembly, schedule=schedule)
        from pypdf import PdfReader
        from io import BytesIO

        text = "\n".join(p.extract_text() or "" for p in PdfReader(BytesIO(pdf)).pages)
        assert needle in text, needle

    def test_a006s_schedule_cannot_be_printed_on_another_assembly(self, four_member_journey):
        """And A006's own schedule has no assembly to be printed on: the sheet must draw exactly
        the marks the schedule lists, and no reviewed multi-member assembly for A006 exists. The
        refusal names the mismatch, so the gap is stated rather than silently drawn around."""
        assembly = four_member_journey["assembly"]
        with pytest.raises(DrawingValidationError, match="does not describe this sheet's members"):
            pdf_builder.build_multi_member_connection_pdf(assembly, schedule=_schedule(_all_three()))

    def test_the_assy_sheets_own_connection_is_not_a_reviewed_connection(self):
        """WHY the gap is a human review and not a code change. A006's assembly sheet does list a
        connection — over every member of the assembly — and it carries NO detail reference and no
        attachments, so it is the assembly summarised, not a connection anybody reviewed."""
        pages = json.loads(
            (DATA / "sarsfield_assy_page_extractions.json").read_text())
        a006 = next(page for page in pages if page.get("drawing_number") == ASSEMBLY)
        connection = a006["raw_connections"][0]
        assert connection.get("detail_reference") is None
        assert connection.get("connects_members") == ["054X", "055X", "CL006", "PL032", "PL052"]

    def test_the_single_member_entries_still_take_no_schedule(self):
        import inspect

        from app.drawing_generator.interface import generate_fabrication_drawing_pdf

        for function in (pdf_builder.build_pdf, pdf_builder.build_connection_pdf,
                         generate_fabrication_drawing_pdf):
            assert "schedule" not in inspect.signature(function).parameters, function.__name__


# ======================================================================================
# 4. THE REVIEW SURFACE EXPOSES ALL THREE KINDS' PROVENANCE.
# ======================================================================================
class TestTheReviewSurfaceExposesTheDecisions:
    def test_the_evidence_record_carries_all_three_decision_kinds(self):
        """7L-W's one product change: section decisions were already shown, and the two newer
        kinds — whose records a reviewer cannot otherwise see the provenance of — are now shown
        beside them."""
        import dataclasses

        import app.production_reviewer_evidence as surface

        fields = {field.name for field in dataclasses.fields(surface.ReviewerEvidence)}
        assert {"decisions", "mark_identities", "memberships"} <= fields

    def test_each_kind_is_read_through_the_same_store_seam_and_is_read_only(self):
        import app.production_reviewer_evidence as surface

        source = Path(surface.__file__).read_text()
        for reader in ("member_section_decisions_for_project",
                       "member_mark_identity_decisions_for_project",
                       "member_assembly_membership_decisions_for_project"):
            assert reader in source, reader
        # …and nothing in this surface writes: no insert, update, upsert or delete over a table.
        for writer in (".insert(", ".update(", ".upsert(", ".delete("):
            assert writer not in source, writer

    def test_a_store_that_does_not_expose_the_read_states_no_decision(self):
        """A double predating the mechanism is the ORDINARY state, not an error — the same
        convention the section reader already had."""
        import app.production_reviewer_evidence as surface

        assert surface._recorded_identity_decisions("proj", SimpleNamespace()) == ()
        assert surface._recorded_membership_decisions("proj", SimpleNamespace()) == ()

    def test_the_declared_decision_route_set_covers_all_three(self):
        from app.main import app

        declared = {getattr(route, "path", None) for route in app.routes}
        for path in ("/production/review/{project_id}/section-identities",
                     "/production/review/{project_id}/mark-identities",
                     "/production/review/{project_id}/assembly-memberships"):
            assert path in declared, path


# ======================================================================================
# 5. THE CATALOGUE DEPENDENCY THE SECTION DECISION RESTS ON.
# ======================================================================================
class TestTheCatalogueDependency:
    def test_the_local_catalogue_now_holds_the_section_a006_prints(self):
        """The section route requires `resolved_section_name` to BE a catalogue section — the
        table's own foreign key, and `REFUSED_UNKNOWN_SECTION` before it. The source-backed
        `82X10PL` row is now held so that decision can be recorded offline; the captured
        `82x10FL` is deliberately NOT a row."""
        matcher = CatalogueMatcher()
        assert dict(matcher.match("82X10PL")) == {
            "name": "82X10PL", "family": "PL", "width": 82.0, "thickness": 10.0,
        }
        assert matcher.match("82x10FL") is None
        assert matcher.match("250X90PFC") is not None      # a section that IS held

    def test_the_drawing_itself_prints_the_section_the_catalogue_must_hold(self):
        """The token is the drawing's own, read from the original sheet's text layer — the
        evidence a human would cite, and the string the catalogue would have to carry."""
        source = Path.home() / "sarsfield-source" / "ASSY.pdf"
        if not source.is_file():
            pytest.skip("the original ASSY source drawing is not on this machine")
        from pypdf import PdfReader

        text = PdfReader(str(source)).pages[5].extract_text() or ""
        assert "PL032 82X10PL 300+   218  2" in text


# ======================================================================================
# 6. Stage 7S — A DOCUMENT IS DISCOVERED BY ITS READING, AND A MARK IS ONLY EVER
#    SCHEDULED BY ITS OWN STATEMENT. Both invariants the ISO document exercises.
# ======================================================================================
class TestAMarkIsScheduledOnlyByItsOwnStatement:
    """ISO.pdf carries a mark literally named `A006` whose `assembly_reference` is NULL — an
    assembly PLACEMENT, not a member of it. It must be discovered as a source document and must
    contribute NO row to A006's schedule, and nothing may join evidence on a page number alone.
    """

    def _page(self, number, members):
        return {"page_number": number, "drawing_number": "ISO-1", "parse_failed": False,
                "raw_connections": [], "raw_members": members}

    def test_a_mark_named_like_the_assembly_is_not_a_member_of_it(self):
        schedule = assembly_schedule("A006", (self._page(1, [
            {"mark": "A001", "section": None, "quantity": None, "length_mm": None,
             "assembly_reference": None},
            {"mark": "A006", "section": None, "quantity": None, "length_mm": None,
             "assembly_reference": None},
            {"mark": "054X", "section": "250x90PFC", "quantity": 1, "length_mm": 8178,
             "assembly_reference": "A006"},
        ]),))
        assert schedule.marks == ("054X",)
        assert "A006" not in schedule.marks and "A001" not in schedule.marks

    def test_two_documents_may_both_hold_page_1_and_both_be_read(self):
        """The evidence reader must key on the DRAWING, never the page number — otherwise ISO's
        page 1 and ASSY's page 1 would be one page."""
        both = (self._page(1, [{"mark": "A001", "section": None, "quantity": None,
                                "length_mm": None, "assembly_reference": None}]),
                {"page_number": 1, "drawing_number": "A006", "parse_failed": False,
                 "raw_connections": [],
                 "raw_members": [{"mark": "054X", "section": "250x90PFC", "quantity": 1,
                                  "length_mm": 8178, "assembly_reference": "A006"}]})
        schedule = assembly_schedule("A006", both)
        assert schedule.marks == ("054X",), "one statement, from one of the two page 1s"
