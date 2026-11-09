"""STAGE 7L-X — A006'S COMPOSED SCHEDULE ON THE EXISTING REVIEWER EVIDENCE PAGE.

WHAT THIS FILE PROVES
=====================
The reviewer can see, on the EXISTING read-only evidence page, exactly why A006's assembly
schedule is blocked — and what it becomes once the three decisions the project already knows how
to record are supplied.

  * with NO decisions, the schedule is CONFLICTED and the page names all three recorded defects:
    PL032's captured `82x10FL` against the other statement's `82x10PL`; PL032's membership
    statements `A006` and `1`; and the `054X`/`054x` spelling collision;
  * with the THREE EXISTING approved decisions, the schedule is COMPLETE over the five marks
    `054X`, `055X`, `CL006`, `PL032`, `PL052`, and the page shows each approved value BESIDE the
    captured one, with no unresolved conflict;
  * evidence that cannot be read is stated as UNAVAILABLE — never as an empty or complete
    schedule;
  * the composition adds no writer, no form and no action.

WHAT THIS DOES NOT CLAIM
========================
That A006 is drawing-ready or released. A COMPLETE schedule is not a drawing: the reviewed
connection — per-member attachments and a location — is still a human review no capture carries.
The page says so and this file asserts it says so.
"""
from __future__ import annotations

import ast
import os
from pathlib import Path
from types import SimpleNamespace

os.environ.setdefault("SUPABASE_URL", "https://a006-schedule-surface.test.supabase.co")
os.environ.setdefault("SUPABASE_SERVICE_ROLE_KEY", "a006-schedule-surface-placeholder-not-a-credential")

import pytest  # noqa: E402

from app import production_reviewer_evidence as evidence  # noqa: E402
from app.cad_engine.assembly_schedule import (  # noqa: E402
    ASSEMBLY_SCHEDULE_COMPLETE,
    ASSEMBLY_SCHEDULE_CONFLICTED,
)
from app.engineering_data.section_matcher import (  # noqa: E402
    RESOLUTION_NONE,
    SectionMatch,
)
from tests.test_real_world_assembly_decision_wiring import _all_three  # noqa: E402
from tests.test_real_world_assembly_schedule_source import (  # noqa: E402
    PROJECT,
    SARSFIELD_FILES,
    _project_store,
)

ASSEMBLY = "A006"
MARKS = ("054X", "055X", "CL006", "PL032", "PL052")


class _Matcher:
    """The live matcher's shape, with no catalogue rows — these tests are about the schedule,
    not about section resolution."""

    reference_identity = SimpleNamespace(
        source_kind="TEST_CATALOGUE", identity_status="TEST", reference_data_digest="0" * 64,
    )

    def resolve(self, token):
        return SectionMatch(drawing_token=str(token), drawing_token_raw=str(token),
                            catalogue_row=None, resolution=RESOLUTION_NONE)

    def match(self, token):
        return None


def _no_recorded_review():
    return SimpleNamespace(code="NO_REVIEW_RECORDED", revisions=(), snapshot=None)


def _store_with_decisions(rows):
    """The real Sarsfield store, plus the three decision reads the page already makes.

    The rows are the EXISTING `_all_three()` fixture — no decision is invented here.
    """
    store = _project_store(*SARSFIELD_FILES)
    stored = rows.get(PROJECT, {})

    def read(kind):
        def _rows(project_id, *, client=None):
            return tuple(stored.get(kind, ())) if project_id == PROJECT else ()
        return _rows

    store.member_section_decisions_for_project = read("sections")
    store.member_mark_identity_decisions_for_project = read("identities")
    store.member_assembly_membership_decisions_for_project = read("memberships")
    return store


def _evidence(store):
    return evidence.build_reviewer_evidence(
        PROJECT,
        section_matcher=_Matcher(),
        repository=store,
        recorded_state=_no_recorded_review(),
        requested_assembly=ASSEMBLY,
    )


def _html(view):
    return evidence.render_reviewer_evidence(view)


# ======================================================================================
# 1. NO DECISIONS — CONFLICTED, and every recorded defect is named.
# ======================================================================================
def test_a006_without_decisions_is_conflicted_and_names_all_three_conflicts():
    view = _evidence(_project_store(*SARSFIELD_FILES))

    assert view.assembly_schedule is not None
    assert view.assembly_schedule.unavailable is False
    schedule = view.assembly_schedule.schedule
    assert schedule.state == ASSEMBLY_SCHEDULE_CONFLICTED
    # The five members, plus `054x` as its OWN row: a spelling collision is reported, never
    # merged, so the reviewer can see the two rows that would double-count one member.
    assert schedule.marks == (*MARKS, "054x")

    pl032 = next(row for row in schedule.rows if row.mark == "PL032")
    # The CAPTURED section is preserved; the other statement's token is visible in the conflict.
    assert pl032.section == "82x10FL"
    assert any("82x10PL" in conflict for conflict in pl032.conflicts)
    # The membership statements the sources make, both of them.
    assert set(pl032.stated_assemblies) == {ASSEMBLY, "1"}
    # The spelling collision, reported and never merged.
    assert schedule.spelling_variants == (("054X", "054x"),)

    html = _html(view)
    for token in (ASSEMBLY, "CONFLICTED", "82x10FL", "82x10PL", "054X", "054x", *MARKS):
        assert token in html, token
    assert "Spelling variants" in html


# ======================================================================================
# 2. THE THREE EXISTING DECISIONS — COMPLETE, approved beside captured.
# ======================================================================================
def test_a006_with_the_three_decisions_is_complete_and_shows_approved_beside_captured():
    view = _evidence(_store_with_decisions(_all_three()))

    schedule = view.assembly_schedule.schedule
    assert schedule.state == ASSEMBLY_SCHEDULE_COMPLETE
    assert schedule.marks == MARKS
    assert schedule.spelling_variants == ()
    assert schedule.untrustworthy == ()

    pl032 = next(row for row in schedule.rows if row.mark == "PL032")
    assert pl032.section == "82x10FL"          # the capture is never rewritten
    assert pl032.approved_section == "82X10PL"  # the human decision sits beside it
    assert pl032.approved_membership == ASSEMBLY
    assert pl032.unresolved_conflicts == ()

    # The schedule applies the SAME records the page's decision tables expose.
    section_decision = next(d for d in view.decisions if d.member_mark == "PL032")
    assert pl032.approved_section == section_decision.resolved_section_name

    html = _html(view)
    for token in ("COMPLETE", "82x10FL", "82X10PL", ASSEMBLY, *MARKS):
        assert token in html, token


# ======================================================================================
# 3. UNAVAILABLE IS ITS OWN STATE — never an empty or complete schedule.
# ======================================================================================
def test_unavailable_evidence_is_explicit_and_never_an_empty_schedule():
    store = _project_store(*SARSFIELD_FILES)
    # The project exists but carries no recorded reading: the boundary raises, it does not
    # answer with an empty assembly.
    store._drawing_sets = []
    store._drawings = []

    view = _evidence(store)
    assert view.assembly_schedule is not None
    assert view.assembly_schedule.unavailable is True
    assert view.assembly_schedule.schedule is None
    assert view.assembly_schedule.unavailable_code == "NO_RECORDED_READING"

    html = _html(view)
    assert "unavailable" in html.lower()
    assert "NO_RECORDED_READING" in html
    assert "not an empty assembly" in html
    assert "Schedule state" not in html, "no schedule state may be shown for unavailable evidence"


# ======================================================================================
# 4. READ-ONLY — no writer, no form, no action.
# ======================================================================================
def test_the_evidence_path_introduces_no_writer_and_renders_no_action():
    tree = ast.parse(Path(evidence.__file__).read_text())
    called = {
        node.func.attr for node in ast.walk(tree)
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
    }
    assert called.isdisjoint({"insert", "update", "delete", "upsert", "rpc"}), called

    html = _html(_evidence(_project_store(*SARSFIELD_FILES)))
    for forbidden in ("<form", "<button", "action=", 'method="post"'):
        assert forbidden not in html, forbidden


# ======================================================================================
# 5. THE PAGE CLAIMS NO DRAWING, APPROVAL OR RELEASE.
# ======================================================================================
def test_a_complete_schedule_is_not_claimed_as_a_drawing_or_release():
    html = _html(_evidence(_store_with_decisions(_all_three()))).lower()
    assert "not a drawing" in html
    assert "does not by itself permit a sheet to be issued" in html
    assert "approved for fabrication" not in html
    assert "ready for fabrication" not in html


# ======================================================================================
# 6. THE DECISION RECORDS THE PAGE ALREADY READS ARE ACTUALLY SHOWN.
# ======================================================================================
def test_recorded_mark_identity_and_membership_decisions_are_rendered():
    """The view carries all three decision kinds; the page must show the human records, not
    only the values the schedule applied. Before this test the renderer dropped both new
    kinds even though `build_reviewer_evidence` had read them."""
    view = _evidence(_store_with_decisions(_all_three()))
    assert len(view.mark_identities) == 1
    assert len(view.memberships) == 1

    html = _html(view)
    for token in (
        "Recorded mark-identity decisions",
        "Recorded assembly-membership decisions",
        "Captured spellings",
        "Canonical mark",
        "054X",
        "054x",
        "the sheet prints 054X",
        "Captured references",
        "Approved assembly",
        "A006",
        "the allocation table names A006",
        "RESOLVED_DOCUMENT",
        "HUMAN_REVIEWED",
    ):
        assert token in html, token


def test_absent_decisions_are_stated_in_every_decision_section():
    """A missing decision is a state the page must state. An omitted section reads as "nothing
    to see" rather than "a human decision has not been recorded"."""
    html = _html(_evidence(_project_store(*SARSFIELD_FILES)))
    for phrase in (
        "No section-identity decision is recorded",
        "No mark-identity decision is recorded",
        "No assembly-membership decision is recorded",
    ):
        assert phrase in html, phrase
    # The blocked row itself is still visible, with both stated assemblies.
    assert "CONFLICTED" in html
    assert "CONFLICTING_ASSEMBLY" in html
    assert "A006, 1" in html


def test_schedule_rows_render_their_source_statements():
    """The schedule row already carries the statements it was composed from, including the
    drawing and page. The page must expose them; a blocked row with no provenance is not
    resolvable."""
    html = _html(_evidence(_project_store(*SARSFIELD_FILES)))
    assert "Source statements" in html
    assert "source statement(s)" in html
    assert "drawing 'A006' page 6" in html


def test_the_membership_view_agrees_with_the_schedule_when_reconstruction_refuses():
    """The document-scoped reconstruction refuses a multi-document project; the project-wide
    schedule still composes. The page must not answer the refusal with "no fabrication mark is
    recorded" while the schedule below lists the marks."""
    view = _evidence(_project_store(*SARSFIELD_FILES))
    assert view.refusal_code == "RECONSTRUCTION_AMBIGUOUS_DOCUMENT"
    assert view.assembly_schedule is not None
    assert view.assembly_schedule.schedule is not None
    assert view.assembly_schedule.schedule.rows
    assert view.assembly_membership is not None
    assert len(view.assembly_membership.members) == len(view.assembly_schedule.schedule.rows)

    html = _html(view)
    assert "No fabrication mark is recorded in the available captures" not in html
    for mark in view.assembly_schedule.schedule.marks:
        assert mark in html, mark
