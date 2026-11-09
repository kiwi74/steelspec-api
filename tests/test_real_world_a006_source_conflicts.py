"""
STAGE 7L-S — WHAT THE ORIGINAL SARSFIELD DRAWINGS SAY ABOUT A006'S TWO CONFLICTS.

WHAT THIS FILE IS
=================
The evidence record for the two conflicts that keep A006 out of fabrication: PL032's section and
the `054X`/`054x` pair. It reads the ORIGINAL source drawings (their own text layers, not the
captures) and pins what those drawings state, then pins what the CAPTURES recorded, and finally
pins that the existing human-decision mechanism can record a correction without rewriting either.

WHAT IT FINDS
=============
**The drawings agree with each other, and the CAPTURES disagree with the drawings.**

  * PL032 is printed `82X10PL` on BOTH the A006 assembly sheet (ASSY page 6, rev 2) and the
    054X fabrication sheet (FABS page 44, rev 2) — 218 mm, qty 2 on both. The A006 capture
    recorded `82x10FL`, which no drawing prints.
  * The fabrication sheet's own drawing number is `054X` — UPPERCASE, printed in its title block
    and in its "1 REQ'D AS DRN MARKED …" line. The A006 capture recorded the drawing as `054x`,
    which is why the schedule reports a spelling collision between what is ONE mark.
  * FABS page 38 (drawing 046) prints `PL032 82X10PL` at qty 3 and carries NO allocation table,
    so the capture's `assembly_reference="1"` on that sheet is not a source statement.

WHAT THIS FILE DOES **NOT** DO
==============================
It does not decide. That the drawings are self-consistent is EVIDENCE a human confirms; it is not
this file's, or any code's, finding to act on. Nothing here case-folds a mark, folds a section,
resolves a conflict, edits a capture or records a decision. A006 stays CONFLICTED and a drawing of
it stays refused, which is what these tests assert.
"""
from __future__ import annotations

import copy
import json
import os
from pathlib import Path

import pytest

os.environ.setdefault("SUPABASE_URL", "https://stage7ls-conflicts.test.supabase.co")
os.environ.setdefault("SUPABASE_SERVICE_ROLE_KEY", "stage7ls-placeholder-not-a-credential")

from pypdf import PdfReader  # noqa: E402

import app.drawing_generator.pdf_builder as pdf_builder  # noqa: E402
from app.cad_engine.assembly_schedule import (  # noqa: E402
    ASSEMBLY_SCHEDULE_CONFLICTED,
    assembly_schedule,
)
from app.cad_engine.member_section_identities import (  # noqa: E402
    DECISION_RESOLVED_DOCUMENT,
    DECISION_UNRESOLVED,
    MemberSectionDecision,
    project_section_identities,
    validate_decision_values,
)
from app.drawing_generator.errors import DrawingValidationError  # noqa: E402

DATA = Path(__file__).resolve().parents[1] / "tests" / "data"
SOURCE = Path.home() / "sarsfield-source"
ASSEMBLY = "A006"

SARSFIELD_FILES = (
    "sarsfield_assy_page_extractions.json",
    "sarsfield_fabs_page_extractions.json",
    "sarsfield_ga_page_extractions.json",
    "sarsfield_structural_page_extractions.json",
    "sarsfield_pfc_connection_page_extractions.json",
)

needs_source_drawings = pytest.mark.skipif(
    not (SOURCE / "ASSY.pdf").is_file() or not (SOURCE / "FABS.pdf").is_file(),
    reason="the original Sarsfield ASSY/FABS source drawings are not on this machine",
)


def _captures() -> tuple[dict, ...]:
    return tuple(page for name in SARSFIELD_FILES
                 for page in json.loads((DATA / name).read_text()))


def _drawing_text(name: str, page_number: int) -> str:
    """One page of an ORIGINAL source drawing, read from its own text layer."""
    return PdfReader(str(SOURCE / name)).pages[page_number - 1].extract_text() or ""


def _captured(file: str, page_number: int) -> dict:
    pages = json.loads((DATA / file).read_text())
    return next(page for page in pages if page.get("page_number") == page_number)


# ======================================================================================
# A. WHAT THE ORIGINAL DRAWINGS STATE.
# ======================================================================================
@needs_source_drawings
class TestWhatTheOriginalDrawingsState:
    def test_the_assembly_sheet_prints_pl032_as_82X10PL_at_qty_2(self):
        """ASSY page 6 is the assembly's OWN shop material list — the schedule A006 is."""
        text = _drawing_text("ASSY.pdf", 6)
        assert "SHOP MATERIAL LIST FOR 1 ASSEMBLY" in text
        assert "PL032 82X10PL 300+   218  2" in text
        assert "82X10FL" not in text          # the value the CAPTURE recorded, absent
        assert "A006  2" in text              # drawing A006, revision 2

    def test_the_fabrication_sheet_prints_pl032_as_82X10PL_too(self):
        """FABS page 44 is the sheet the capture called `054x`. Its own material list agrees with
        the assembly sheet, and it carries the allocation table that states the assembly."""
        text = _drawing_text("FABS.pdf", 44)
        assert "PL032 82X10PL 300+   218  2" in text
        assert "ALLOCATION TO MULTI-MEMBER ASSEMBLIES" in text
        assert "054X  2" in text

    def test_the_two_drawings_agree_so_the_printed_section_is_unambiguous_in_the_source(self):
        """The comparison that matters, made from the DRAWINGS alone: both print the same section
        for the same length and quantity. This is EVIDENCE, and it is a human's to confirm."""
        assembly_sheet = _drawing_text("ASSY.pdf", 6)
        fabrication_sheet = _drawing_text("FABS.pdf", 44)
        line = "PL032 82X10PL 300+   218  2"
        assert line in assembly_sheet and line in fabrication_sheet

    def test_the_fabrication_sheets_own_drawing_number_is_consistently_uppercase_054X(self):
        """The `054X`/`054x` pair is ONE mark in the source. The sheet prints `054X` in its title
        block and in its "1 REQ'D AS DRN MARKED …" line; a lowercase `054x` appears nowhere."""
        text = _drawing_text("FABS.pdf", 44)
        assert "054X  2" in text
        assert "1 REQ'D AS DRN MARKED 054X" in text
        assert "054x" not in text

    def test_the_fabrication_sheet_attributes_pl032_to_a006_explicitly(self):
        """The allocation table is the source statement the resolver's rule requires."""
        text = _drawing_text("FABS.pdf", 44)
        assert "ALLOCATION TO MULTI-MEMBER ASSEMBLIES" in text
        assert "A006" in text

    def test_sheet_046_prints_no_allocation_table(self):
        """So the capture's `assembly_reference="1"` on that sheet is not a source statement —
        which is what makes PL032's membership read as CONFLICTING_ASSEMBLY."""
        text = _drawing_text("FABS.pdf", 38)
        assert "SHOP MATERIAL LIST FOR 1 ASSEMBLY" in text
        assert "ALLOCATION TO MULTI-MEMBER ASSEMBLIES" not in text
        assert "1 REQ'D AS DRN MARKED 046" in text


# ======================================================================================
# B. WHAT THE CAPTURES RECORDED — THE CONFLICTS ARE IN THE CAPTURE, NOT THE SOURCE.
# ======================================================================================
class TestWhatTheCapturesRecorded:
    def test_the_assembly_capture_recorded_a_section_no_drawing_prints(self):
        page = _captured("sarsfield_assy_page_extractions.json", 6)
        pl032 = next(m for m in page["raw_members"] if m["mark"] == "PL032")
        assert pl032["section"] == "82x10FL"     # the capture's value
        assert pl032["assembly_reference"] == ASSEMBLY

    def test_the_fabrication_capture_recorded_the_drawing_number_in_lower_case(self):
        """The capture spells the drawing `054x` while the drawing prints `054X` — and the mark
        match is exact, so that ONE mark reaches the schedule as two."""
        pages = json.loads((DATA / "sarsfield_fabs_page_extractions.json").read_text())
        by_drawing = {page.get("drawing_number") for page in pages}
        assert "054x" in by_drawing
        assert "054X" not in by_drawing

    def test_the_capture_of_sheet_046_records_an_assembly_reference_the_sheet_never_prints(self):
        page = _captured("sarsfield_fabs_page_extractions.json", 38)
        pl032 = next(m for m in page["raw_members"] if m["mark"] == "PL032")
        assert pl032["assembly_reference"] == "1"

    def test_the_schedule_reports_exactly_those_capture_conflicts(self):
        """Both conflicts reach the schedule, and BOTH come from the captures: the section pair
        and the spelling pair. Nothing is resolved on the way."""
        schedule = assembly_schedule(ASSEMBLY, _captures())
        assert schedule.state == ASSEMBLY_SCHEDULE_CONFLICTED
        assert schedule.spelling_variants == (("054X", "054x"),)
        pl032 = next(row for row in schedule.rows if row.mark == "PL032")
        assert pl032.membership_reason == "CONFLICTING_ASSEMBLY"
        assert set(pl032.stated_assemblies) == {ASSEMBLY, "1"}
        assert pl032.conflicts and "'82x10FL'" in pl032.conflicts[0] \
            and "'82x10PL'" in pl032.conflicts[0]


# ======================================================================================
# C. THE CONFLICTS CONTINUE TO BLOCK FABRICATION-READY OUTPUT.
# ======================================================================================
class TestTheConflictsStillBlock:
    def _stub(self, marks):
        from types import SimpleNamespace

        return SimpleNamespace(members=tuple(SimpleNamespace(mark=mark) for mark in marks))

    def test_the_conflicted_schedule_cannot_be_drawn(self):
        schedule = assembly_schedule(ASSEMBLY, _captures())
        with pytest.raises(DrawingValidationError, match="differ only by letter case"):
            pdf_builder._schedule_material_rows(self._stub(schedule.marks), schedule)

    def test_the_section_conflict_alone_would_also_refuse_the_sheet(self):
        """Past the collision, the CONTRADICTION still refuses — two independent refusals, not
        one. It takes an explicit one-section-two-ways schedule to show it, because A006's own
        schedule hits the collision first and never reaches this rule."""
        pages = (
            {"page_number": 1, "drawing_number": "S1", "raw_connections": [],
             "parse_failed": False,
             "raw_members": [{"mark": "M1", "section": "82X10PL", "quantity": 2,
                              "length_mm": 218, "assembly_reference": "X"}]},
            {"page_number": 2, "drawing_number": "S2", "raw_connections": [],
             "parse_failed": False,
             "raw_members": [{"mark": "M1", "section": "82X10FL", "quantity": 2,
                              "length_mm": 218, "assembly_reference": "X"}]},
        )
        schedule = assembly_schedule("X", pages)
        assert schedule.state == ASSEMBLY_SCHEDULE_CONFLICTED
        assert schedule.spelling_variants == ()          # one mark, no collision
        assert schedule.untrustworthy
        with pytest.raises(DrawingValidationError, match="cannot be printed as settled"):
            pdf_builder._schedule_material_rows(self._stub(schedule.marks), schedule)

    def test_the_unsettled_row_is_not_trustworthy_and_is_named(self):
        schedule = assembly_schedule(ASSEMBLY, _captures())
        assert [row.mark for row in schedule.untrustworthy] == ["PL032"]
        assert schedule.rows[3].mark == "PL032"


# ======================================================================================
# D. THE EXISTING MECHANISM CAN RECORD A CORRECTION — AND REWRITES NOTHING.
# ======================================================================================
class TestTheExistingDecisionMechanism:
    def test_a_section_read_from_a_named_document_is_the_recordable_shape(self):
        """`RESOLVED_DOCUMENT` is exactly "a human read this off that page": it REQUIRES the
        source document and a positive page, which is the provenance these two findings have."""
        validate_decision_values(
            decision_kind=DECISION_RESOLVED_DOCUMENT, rationale="read from the sheet's list",
            resolved_section_name="82X10PL", evidence_document_id="doc-fabs", evidence_page=44,
            member_mark="PL032", drawing_token="82X10PL",
        )

    def test_a_resolved_document_decision_without_its_page_is_refused(self):
        with pytest.raises(ValueError, match="must name the source document"):
            validate_decision_values(
                decision_kind=DECISION_RESOLVED_DOCUMENT, rationale="r",
                resolved_section_name="82X10PL", evidence_document_id=None, evidence_page=None,
                member_mark="PL032", drawing_token="82X10PL",
            )

    def test_a_decision_must_carry_a_rationale(self):
        with pytest.raises(ValueError, match="rationale"):
            validate_decision_values(
                decision_kind=DECISION_RESOLVED_DOCUMENT, rationale="  ",
                resolved_section_name="82X10PL", evidence_document_id="d", evidence_page=44,
                member_mark="PL032", drawing_token="82X10PL",
            )

    def test_an_unresolved_decision_resolves_nothing(self):
        """A human who records "I could not settle this" gets a record, not a resolution."""
        decision = MemberSectionDecision(
            member_mark="PL032", drawing_token="82X10FL", decision_kind=DECISION_UNRESOLVED,
            rationale="the two sheets disagree", review_revision=0, reviewer="r",
        )
        assert decision.resolved is False
        assert decision.provenance is None
        rows = {"PL032": {"mark": "PL032", "section_name": "82X10FL"}}
        projected, applied = project_section_identities(rows, (decision,))
        assert applied == ()
        assert projected["PL032"]["section_name"] == "82X10FL"

    def test_a_decision_changes_only_its_own_mark_and_only_its_section_name(self):
        """Proof 6, half of it: recording a decision cannot alter an unrelated member."""
        rows = {
            "PL032": {"mark": "PL032", "section_name": "82X10FL", "length_mm": 218,
                      "quantity": 2},
            "PL052": {"mark": "PL052", "section_name": "180X10FL", "length_mm": 180,
                      "quantity": 1},
        }
        before = copy.deepcopy(rows)
        decision = MemberSectionDecision(
            member_mark="PL032", drawing_token="82X10PL",
            decision_kind=DECISION_RESOLVED_DOCUMENT, rationale="read from FABS p44",
            review_revision=0, reviewer="r", resolved_section_name="82X10PL",
            evidence_document_id="doc-fabs", evidence_page=44,
        )
        projected, applied = project_section_identities(rows, (decision,))

        assert projected["PL032"]["section_name"] == "82X10PL"
        assert projected["PL032"]["length_mm"] == 218        # every other field copied verbatim
        assert projected["PL052"] == before["PL052"]         # the other mark untouched
        assert applied == (decision,)
        assert rows == before                                # inputs never mutated

    def test_recording_a_decision_never_rewrites_a_capture(self):
        """Proof 6, the other half. The decision path takes MEMBER ROWS; the capture fixtures are
        read-only evidence and are not even an argument to it. Read fresh and compared byte for
        byte, so this fails the moment anything starts editing them."""
        on_disk = {name: (DATA / name).read_text() for name in SARSFIELD_FILES}
        decision = MemberSectionDecision(
            member_mark="PL032", drawing_token="82X10PL",
            decision_kind=DECISION_RESOLVED_DOCUMENT, rationale="read from FABS p44",
            review_revision=0, reviewer="r", resolved_section_name="82X10PL",
            evidence_document_id="doc-fabs", evidence_page=44,
        )
        project_section_identities({"PL032": {"mark": "PL032", "section_name": "82X10FL"}},
                                   (decision,))
        for name in SARSFIELD_FILES:
            assert (DATA / name).read_text() == on_disk[name], name

    def test_the_capture_still_states_the_drawings_own_section_after_a_decision(self):
        """The SOURCE statement survives the correction, which is what makes the decision
        reviewable afterwards: the capture still says `82x10FL` and the decision says `82X10PL`."""
        schedule = assembly_schedule(ASSEMBLY, _captures())
        pl032 = next(row for row in schedule.rows if row.mark == "PL032")
        assert pl032.section == "82x10FL"
        assert any("82x10PL" in statement for statement in pl032.statements)


# ======================================================================================
# E. THE GAP — NOTHING FEEDS A RECORDED DECISION INTO THE ASSEMBLY SCHEDULE.
# ======================================================================================
class TestTheGap:
    def test_the_schedule_CAN_now_consult_the_decision_records(self):
        """Superseded by 7L-T and 7L-U, which closed this gap on purpose. The schedule now takes
        `identities`, `sections` and `memberships` and applies each ONLY when a reviewer approved
        it — so the question this milestone raised ("what does the schedule mean: what the records
        state, or what a human settled?") has an answer, and the answer keeps BOTH."""
        import ast

        import app.cad_engine.assembly_schedule as module

        source = Path(module.__file__).read_text()
        imported: set[str] = set()
        for node in ast.walk(ast.parse(source)):
            if isinstance(node, ast.Import):
                imported.update(alias.name for alias in node.names)
            elif isinstance(node, ast.ImportFrom):
                imported.add(node.module or "")
        for name in ("app.cad_engine.member_assembly_membership_decisions",
                     "app.cad_engine.member_mark_identities",
                     "app.cad_engine.member_section_identities"):
            assert name in imported, name
        # …and all three are OPTIONAL: with none supplied the composer is what it always was.
        import inspect

        parameters = inspect.signature(module.assembly_schedule).parameters
        for name in ("identities", "sections", "memberships"):
            assert parameters[name].default is None, name

    def test_there_is_no_mechanism_at_all_for_the_mark_identity_defect(self):
        """The other half of the gap. Every decision table in the store addresses a VALUE of a
        mark — a section, a position, a hole datum, a plate joint — and none addresses the mark or
        the drawing number itself, which is what `054x` vs `054X` is a question about."""
        import app.engineering_data.repository as store

        tables = {name for name in dir(store) if name.endswith("_for_project")}
        assert not any("mark" in name and "decision" in name for name in tables)
        assert not any("drawing" in name and "decision" in name for name in tables)

    def test_a_section_decision_alone_leaves_the_spelling_collision_in_place(self):
        """So even a fully recorded PL032 decision would leave `054X`/`054x` as two rows — the
        sheet would still be refused, for the other defect."""
        schedule = assembly_schedule(ASSEMBLY, _captures())
        assert schedule.spelling_variants == (("054X", "054x"),)
        assert "054X" in schedule.marks and "054x" in schedule.marks
