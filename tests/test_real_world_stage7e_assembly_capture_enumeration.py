"""STAGE 7E — PROJECT-WIDE CAPTURE ENUMERATION FOR ASSEMBLY MEMBERSHIP.

WHAT THIS PROVES
================
The Steel Member Schedule derives each member's assembly from the project's OWN captured pages.
STAGE 7D derived it from the drawings its persisted member and connection rows happened to name —
so a sheet that states a mark's assembly but produced NO persisted member or connection row was
never read, and a conflict stated only on such a sheet could be hidden. Since STAGE 7E the report
enumerates the project's drawings through the repository's existing project-scoped path
(`drawing_sets_for_project` → `drawings_for_drawing_set`), which is a superset of the drawings the
persisted rows name:

  * A — a sheet that states nothing is still read, and adds nothing;
  * B — a sheet with NO persisted member or connection row can supply the explicit statement;
  * C — a sheet with NO persisted member or connection row can state the CONTRADICTION, and then
    neither reference wins;
  * a drawing set belonging to ANOTHER project is never read (project scoping);
  * each drawing's captures are read through the report's EXISTING cached boundary — once per
    drawing, never by a second implementation;
  * an unreadable capture read, and an enumeration the report cannot complete, both leave every
    member reading `Evidence unavailable` rather than a result the report cannot stand behind;
  * the Stage 7B `Review` and Stage 7D `Assembly Membership` columns and every other column remain;
  * the repository's OWN authorized Sarsfield capture still leaves marks 041 and 043 unresolved.

The schedule is rendered through the REAL `generate_report_pdf`, offline, with the report's own
fake read boundary extended to answer the drawing-enumeration reads. No external drawing or
third-party fixture is touched; the one fixture used is the repository's own authorized Sarsfield
capture. Nothing is persisted and nothing is written.

READ-ONLY: no capture, external drawing, production data, credential or migration is touched.
"""
from __future__ import annotations

import os

os.environ.setdefault("SUPABASE_URL", "https://stage7e-capture-enumeration.test.supabase.co")
os.environ.setdefault("SUPABASE_SERVICE_ROLE_KEY", "stage7e-placeholder")

import pytest  # noqa: E402

from app.cad_engine.assembly_membership import (  # noqa: E402
    ASSEMBLY_MEMBERSHIP_UNRESOLVED,
    MEMBERSHIP_CONFLICTING_ASSEMBLY,
    MEMBERSHIP_EXPLICIT_STATEMENT,
    assembly_membership_across_pages,
)
from app.engineering_data.page_extraction_capture import accumulated_page_mappings  # noqa: E402
from app.report import pdf_generator  # noqa: E402
from tests.test_real_world_assembly_membership_schedule import (  # noqa: E402
    DRAWING_SET,
    PROJECT,
    _RepoClient,
    _capture_row,
    _member,
    _schedule,
)

MARK = "X"
DRAWING_A = "D-A"   # the ONLY drawing a persisted member row names
DRAWING_B = "D-B"   # captured, but NO persisted member or connection row
DRAWING_C = "D-C"   # captured, but NO persisted member or connection row


def _page(number, reference, *, drawing_number):
    return {"page_number": number, "drawing_number": drawing_number, "revision": "2",
            "parse_failed": False,
            "raw_members": [{"mark": MARK, "assembly_reference": reference}],
            "raw_connections": []}


#: A — the persisted member's own sheet: the mark is there, with NO assembly reference.
PAGE_A = _capture_row(_page(1, None, drawing_number="A006"), drawing=DRAWING_A)
#: B — a sheet with no persisted row, stating the mark belongs to A006.
PAGE_B = _capture_row(_page(2, "A006", drawing_number="A006"), drawing=DRAWING_B)
#: C — a sheet with no persisted row, stating the OPPOSITE: the mark belongs to A007.
PAGE_C = _capture_row(_page(3, "A007", drawing_number="A007"), drawing=DRAWING_C)


def _text(captures, monkeypatch, *, members=None, **client_kwargs):
    """The rendered schedule, with the report's reads answered in memory.

    The project's drawings default to the drawing ids the capture rows name — so B and C EXIST as
    drawings of this project while NO persisted member or connection row names them, which is the
    whole of what STAGE 7E is about.
    """
    client = _RepoClient(captures, **client_kwargs)
    rows = members if members is not None else [_member(MARK, drawing=DRAWING_A)]
    return _schedule(rows, captures, monkeypatch, repo_client=client), client


def _pages(captures):
    """The pages the report derives from, in the report's own enumeration order."""
    pages: list = []
    for drawing_id in sorted({row["drawing_id"] for row in captures}):
        pages.extend(accumulated_page_mappings(
            [row for row in captures if row["drawing_id"] == drawing_id]))
    return pages


# ======================================================================================
# A/B/C — the regression the stage exists for.
# ======================================================================================
class TestCapturedSheetsWithNoPersistedRow:
    def test_a_b_and_c_are_all_read_and_the_references_conflict(self, monkeypatch):
        """A states nothing, B states A006, C states A007 — and NEITHER is selected."""
        text, client = _text([PAGE_A, PAGE_B, PAGE_C], monkeypatch)
        # Every drawing of the project was read, B and C included, and each exactly once.
        assert sorted(client.capture_reads) == [DRAWING_A, DRAWING_B, DRAWING_C]
        assert "Conflicting" in text
        assert "A006 —" not in text and "A007 —" not in text
        # …and the resolver's own verdict, not the rendered pill's, is the authority.
        membership = assembly_membership_across_pages(MARK, _pages([PAGE_A, PAGE_B, PAGE_C]))
        assert membership.state == ASSEMBLY_MEMBERSHIP_UNRESOLVED
        assert membership.reason == MEMBERSHIP_CONFLICTING_ASSEMBLY
        assert membership.assembly_reference is None

    def test_b_alone_supplies_the_explicit_statement_without_a_persisted_row(self, monkeypatch):
        """The only persisted row is A's. B has no member or connection row, yet is read."""
        text, client = _text([PAGE_A, PAGE_B], monkeypatch)
        assert "A006 — explicit source statement" in text
        assert "drawing A006 page 2 revision 2" in text
        assert text.count("A006 — explicit source statement") == 1
        assert DRAWING_B in client.capture_reads
        membership = assembly_membership_across_pages(MARK, _pages([PAGE_A, PAGE_B]))
        assert membership.reason == MEMBERSHIP_EXPLICIT_STATEMENT
        assert membership.assembly_reference == "A006"

    def test_the_persisted_row_is_not_required_to_name_the_stating_sheet(self, monkeypatch):
        """C is named by no persisted row of any kind, and its statement is still read.

        A states nothing, so C's A007 is the only statement any sheet makes: the resolver states
        it, with C's own page beneath it. The persisted row names only A.
        """
        text, client = _text([PAGE_A, PAGE_C], monkeypatch)
        assert client.capture_reads == [DRAWING_A, DRAWING_C]
        assert "A007 — explicit source statement" in text
        assert "drawing A007 page 3 revision 2" in text


# ======================================================================================
# Scoping and the read boundary.
# ======================================================================================
class TestScopingAndTheReadBoundary:
    def test_another_projects_drawing_set_is_never_read(self, monkeypatch):
        """A set under ANOTHER project is not this project's page set, so it is not read."""
        foreign = _capture_row(_page(9, "A007", drawing_number="A007"), drawing="D-OTHER")
        text, client = _text(
            [PAGE_A, PAGE_B, foreign], monkeypatch,
            drawing_sets=[{"id": DRAWING_SET, "project_id": PROJECT,
                           "drawing_ids": [DRAWING_A, DRAWING_B]},
                          {"id": "S-OTHER", "project_id": "P-OTHER",
                           "drawing_ids": ["D-OTHER"]}],
        )
        assert "D-OTHER" not in client.capture_reads
        assert "A006 — explicit source statement" in text
        assert "Conflicting" not in text
        assert "A007" not in text

    def test_each_drawing_is_read_once_through_the_existing_cached_boundary(self, monkeypatch):
        """Two members, three drawings: one capture read per drawing, never per member."""
        text, client = _text([PAGE_A, PAGE_B, PAGE_C], monkeypatch,
                             members=[_member(MARK, drawing=DRAWING_A),
                                      _member("Y", drawing=DRAWING_B, page=2)])
        assert sorted(client.capture_reads) == [DRAWING_A, DRAWING_B, DRAWING_C]
        assert len(client.capture_reads) == 3
        # The second member's own sheet states nothing for it, so no assembly is invented.
        assert "No captured row" in text

    def test_the_enumeration_reads_the_projects_own_drawing_sets(self, monkeypatch):
        """The drawings come from `drawing_sets_for_project` → `drawings_for_drawing_set`."""
        text, client = _text([PAGE_A], monkeypatch)
        assert client.capture_reads == [DRAWING_A]
        # A's only sheet states the mark with no assembly reference, so nothing is invented.
        assert "Not stated" in text


# ======================================================================================
# What must degrade, and what must not change.
# ======================================================================================
class TestUnavailableAndUnchanged:
    def test_an_unreadable_capture_read_stays_unavailable(self, monkeypatch):
        text, _client = _text([PAGE_A, PAGE_B], monkeypatch, fail_drawings=(DRAWING_B,))
        assert "Evidence unavailable" in text
        assert "explicit source statement" not in text

    def test_a_failed_enumeration_is_unavailable_not_a_confident_result(self, monkeypatch):
        """A page set the report cannot enumerate is one it cannot vouch for."""
        text, _client = _text([PAGE_A, PAGE_B], monkeypatch, fail_sets=True)
        assert "Evidence unavailable" in text
        assert "explicit source statement" not in text
        assert "Conflicting" not in text

    def test_missing_and_conflicting_membership_are_unchanged(self, monkeypatch):
        text, _client = _text([PAGE_A, PAGE_B], monkeypatch,
                              members=[_member(MARK, drawing=DRAWING_A),
                                       _member("ZZ9", drawing=DRAWING_A)])
        assert "A006 — explicit source statement" in text          # MARK now resolves
        assert "No captured row" in text                           # ZZ9 is on no sheet at all

    def test_the_stage_7b_and_7d_columns_remain(self, monkeypatch):
        text, _client = _text([PAGE_A, PAGE_B], monkeypatch,
                              members=[_member(MARK, review_status="review_required",
                                               drawing=DRAWING_A)])
        for heading in ("Mark", "Section", "Length (mm)", "Qty", "Total (kg)", "Source",
                        "Section Status", "AI Confidence", "Review", "Assembly Membership"):
            assert heading in text, heading
        assert pdf_generator.MEMBER_REVIEW_LABELS["review_required"][0] in text
        assert "A006 — explicit source statement" in text

    def test_marks_041_and_043_stay_unresolved_with_the_repository_fixture(self, monkeypatch):
        """The repository's OWN authorized Sarsfield capture: neither mark states an assembly."""
        from app.accuracy.sarsfield_set import sarsfield_documents

        captures = [_capture_row(dict(page, parse_failed=False))
                    for page in sarsfield_documents()["fabs"]]
        text, _client = _text(captures, monkeypatch,
                              members=[_member("041"), _member("043")])
        assert "Not stated" in text
        assert "explicit source statement" not in text
        assert "Conflicting" not in text


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(pytest.main([__file__, "-q"]))
