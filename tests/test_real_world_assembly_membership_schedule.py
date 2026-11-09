"""STAGE 7D — EVIDENCE-BASED ASSEMBLY MEMBERSHIP IN THE FABRICATION SCHEDULE.

WHAT THIS PROVES
================
The Steel Member Schedule shows the assembly a member's OWN source statement names, derived at
report time from the project's captured pages by the EXISTING explicit-only resolver — nothing
persisted, no second membership rule:

  * an explicit reference appears WITH the source page it was read from, and reads as an
    *explicit source statement* — never as Verified, Approved or human-reviewed;
  * a member the source does not place in an assembly reads `Not stated`;
  * two different references across captured pages read `Conflicting`, and NEITHER wins;
  * a mark with no captured row reads `No captured row` — no assembly is invented;
  * captures that cannot be read read `Evidence unavailable` for every member, rather than a
    result the report cannot stand behind;
  * the Stage 7B `Review` column and every existing column remain.

The schedule is rendered through the REAL `generate_report_pdf`, offline, with the report's own
fake read boundary extended to answer the capture reads — the same in-memory approach the report's
tests already use. No external drawing or third-party fixture is touched; the one fixture used is
the repository's own authorized Sarsfield capture.

READ-ONLY: no capture, external drawing, production data, credential or migration is touched.
"""
from __future__ import annotations

import os

os.environ.setdefault("SUPABASE_URL", "https://assembly-schedule.test.supabase.co")
os.environ.setdefault("SUPABASE_SERVICE_ROLE_KEY", "assembly-schedule-placeholder")

import pytest  # noqa: E402

from app.report import pdf_generator  # noqa: E402
from tests.test_real_world_j4_production_extraction_report_truth import (  # noqa: E402
    _ReportSupabase,
    _pdf_text,
)

PROJECT = "P-ASSEMBLY"
DRAWING = "D-1"
DRAWING_SET = "S-1"


# --------------------------------------------------------------------------------------
# The read boundary: the report's own fake, PLUS the capture reads the resolver needs.
# --------------------------------------------------------------------------------------
class _Query:
    """One repository query: `select`/`order`/`eq` recorded, answered in-process."""

    def __init__(self, client, table):
        self._client, self._table = client, table
        self._filters: dict = {}

    def select(self, *a, **k):
        return self

    def order(self, *a, **k):
        return self

    def eq(self, column, value, *a, **k):
        self._filters[column] = value
        return self

    def execute(self):
        return type("R", (), {"data": self._client.rows(self._table, dict(self._filters))})


class _RepoClient:
    """`app.engineering_data.repository`'s client, answering EVERY read the report makes.

    STAGE 7E: the report enumerates the project's drawings through the repository's own
    `drawing_sets_for_project` → `drawings_for_drawing_set`, then reads each drawing's captures.
    This fake answers all three tables, each filtered by the column the repository function filters
    on — `drawing_sets.project_id`, `drawings.drawing_set_id`, the capture table's `drawing_id` —
    and RAISES on any other table, so an unanticipated read cannot pass silently.

    A project's drawings default to the drawing ids its capture rows name, so a test that supplies
    captures alone describes a project in which every captured sheet EXISTS (as it must in
    production). `drawing_sets` may be given explicitly to place a set under another project, which
    is how scoping is proved. `fail_drawings` makes a drawing's capture read FAIL and `fail_sets`
    makes the enumeration itself fail, which is how the 'evidence unavailable' cases are exercised
    without any external file. `capture_reads` records which drawings were read, and in what order,
    so a test can see that the cache — not a second implementation — did the reading.
    """

    def __init__(self, captures, fail_drawings=(), *, drawing_sets=None, fail_sets=False,
                 project_id=PROJECT):
        self.captures = list(captures)
        self.fail_drawings = set(fail_drawings)
        self.fail_sets = fail_sets
        self.project_id = project_id
        self.capture_reads: list = []
        self.drawing_sets = (
            [dict(s) for s in drawing_sets] if drawing_sets is not None
            else [{"id": DRAWING_SET, "project_id": project_id,
                   "drawing_ids": sorted({r.get("drawing_id") for r in self.captures
                                          if r.get("drawing_id")})}]
        )

    def table(self, name):
        return _Query(self, name)

    def rows(self, table, filters):
        if table == "drawing_sets":
            if self.fail_sets:
                raise RuntimeError("the drawing-set read failed")
            return [{"id": s["id"], "project_id": s.get("project_id")}
                    for s in self.drawing_sets if s.get("project_id") == filters.get("project_id")]
        if table == "drawings":
            wanted = filters.get("drawing_set_id")
            return [{"id": drawing_id, "drawing_set_id": s["id"]}
                    for s in self.drawing_sets if s["id"] == wanted
                    for drawing_id in s.get("drawing_ids", [])]
        if table == "page_extraction_captures":
            drawing_id = filters.get("drawing_id")
            self.capture_reads.append(drawing_id)
            if drawing_id in self.fail_drawings:
                raise RuntimeError("the capture read failed")
            return [dict(r) for r in self.captures if r.get("drawing_id") == drawing_id]
        raise AssertionError(f"the report read an unexpected table: {table!r}")


def _page(number, members, *, drawing="A006", revision="2"):
    return {"page_number": number, "drawing_number": drawing, "revision": revision,
            "parse_failed": False, "raw_members": list(members), "raw_connections": []}


def _capture_row(payload, *, drawing=DRAWING):
    """One recorded capture row, in the shape `accumulated_page_mappings` reads."""
    return {"payload": payload, "page_number": payload["page_number"], "parse_failed": False,
            "drawing_id": drawing, "captured_at": "2026-01-01", "analysis_run_id": "run-1"}


def _member(mark, *, page=6, drawing=DRAWING, review_status="extracted"):
    return {"mark": mark, "section_name": "150UB14", "section_name_raw": "150UB14",
            "length_mm": 4200, "quantity": 1, "total_weight_kg": 62.4, "weight_per_metre": 14.9,
            "source_page": page, "source_drawing": "003", "source_drawing_id": drawing,
            "review_status": review_status, "section_resolution": "EXACT", "confidence": "high",
            "grade": "300"}


def _schedule(members, captures, monkeypatch, *, fail_drawings=(), legacy=False,
              drawing_sets=None, repo_client=None):
    if legacy:
        for member in members:
            member["source_page"] = None
            member["source_drawing"] = None
            member["source_drawing_id"] = None
    import app.engineering_data.repository as repo

    monkeypatch.setattr(repo, "supabase",
                        repo_client or _RepoClient(captures, fail_drawings,
                                                   drawing_sets=drawing_sets))
    monkeypatch.setattr(pdf_generator, "supabase",
                        _ReportSupabase({"name": PROJECT, "unmatched_sections": []}, members, []))
    return " ".join(_pdf_text(pdf_generator.generate_report_pdf(PROJECT)).split())


# ======================================================================================
# 1-4 — the four membership states.
# ======================================================================================
class TestTheMembershipStates:
    def test_an_explicit_reference_appears_with_its_source_provenance(self, monkeypatch):
        captures = [_capture_row(_page(6, [{"mark": "054X", "assembly_reference": "A006"}]))]
        text = _schedule([_member("054X")], captures, monkeypatch)
        assert "A006 — explicit source statement" in text
        assert "drawing A006 page 6 revision 2" in text

    def test_a_member_with_no_reference_reads_not_stated(self, monkeypatch):
        captures = [_capture_row(_page(6, [{"mark": "041", "assembly_reference": None}]))]
        text = _schedule([_member("041")], captures, monkeypatch)
        assert "Not stated" in text
        assert "explicit source statement" not in text

    def test_two_references_read_conflicting_and_neither_wins(self, monkeypatch):
        captures = [_capture_row(_page(6, [{"mark": "X9", "assembly_reference": "A006"}],
                                      drawing="A006")),
                    _capture_row(_page(1, [{"mark": "X9", "assembly_reference": "A007"}],
                                      drawing="A007"))]
        text = _schedule([_member("X9")], captures, monkeypatch)
        assert "Conflicting" in text
        assert "A006 —" not in text and "A007 —" not in text

    def test_a_member_absent_from_the_captures_gets_no_invented_assembly(self, monkeypatch):
        captures = [_capture_row(_page(6, [{"mark": "054X", "assembly_reference": "A006"}]))]
        text = _schedule([_member("ZZ9")], captures, monkeypatch)
        assert "No captured row" in text
        assert "A006 —" not in text

    def test_unreadable_captures_read_evidence_unavailable(self, monkeypatch):
        captures = [_capture_row(_page(6, [{"mark": "054X", "assembly_reference": "A006"}]))]
        text = _schedule([_member("054X")], captures, monkeypatch, fail_drawings=(DRAWING,))
        assert "Evidence unavailable" in text
        assert "explicit source statement" not in text

    def test_an_empty_capture_set_is_unavailable_not_explicit(self, monkeypatch):
        text = _schedule([_member("054X")], [], monkeypatch)
        assert "Evidence unavailable" in text
        assert "explicit source statement" not in text


# ======================================================================================
# 5-8 — the fixture, the wording, and what must not change.
# ======================================================================================
class TestTheFixtureAndTheBoundaries:
    def test_marks_041_and_043_stay_unresolved_with_the_repository_fixture(self, monkeypatch):
        """The repository's OWN authorized Sarsfield capture: neither mark states an assembly."""
        from app.accuracy.sarsfield_set import sarsfield_documents

        captures = [_capture_row(dict(page, parse_failed=False))
                    for page in sarsfield_documents()["fabs"]]
        text = _schedule([_member("041"), _member("043")], captures, monkeypatch)
        assert "Not stated" in text
        assert "A006" not in text.replace("A006", "", 0) or "A006" not in text
        assert "explicit source statement" not in text

    def test_no_membership_label_makes_a_verification_claim(self):
        for label, _colour in pdf_generator._ASSEMBLY_MEMBERSHIP_LABELS.values():
            for word in ("Verified", "Approved", "Human", "Reviewed", "Confirmed"):
                assert word not in label, (label, word)
        assert pdf_generator._ASSEMBLY_UNAVAILABLE[0]
        for word in ("Verified", "Approved", "Human", "Reviewed", "Confirmed"):
            assert word not in pdf_generator._ASSEMBLY_UNAVAILABLE[0], word

    def test_the_stage_7b_review_column_and_every_existing_column_remain(self, monkeypatch):
        captures = [_capture_row(_page(6, [{"mark": "054X", "assembly_reference": "A006"}]))]
        text = _schedule([_member("054X", review_status="review_required")], captures, monkeypatch)
        for heading in ("Mark", "Section", "Length (mm)", "Qty", "Total (kg)", "Source",
                        "Section Status", "AI Confidence", "Review", "Assembly Membership"):
            assert heading in text, heading
        assert pdf_generator.MEMBER_REVIEW_LABELS["review_required"][0] in text

    def test_both_schedule_branches_carry_the_column(self, monkeypatch):
        captures = [_capture_row(_page(6, [{"mark": "054X", "assembly_reference": "A006"}]))]
        sourced = _schedule([_member("054X")], captures, monkeypatch)
        legacy = _schedule([_member("054X")], captures, monkeypatch, legacy=True)
        for text in (sourced, legacy):
            assert "Assembly Membership" in text
        # The sourced branch reaches the captures through the member's own drawing link…
        assert "A006 — explicit source statement" in sourced
        # …and so does a LEGACY row, which names no drawing of its own: since STAGE 7E the report
        # enumerates the PROJECT's captured pages, so a statement a sheet makes about this mark is
        # read even when the member row cannot say which drawing it came from. The provenance is
        # the CAPTURE's own page label, so it is shown for either branch.
        assert "A006 — explicit source statement" in legacy
        assert "drawing A006 page 6 revision 2" in legacy


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(pytest.main([__file__, "-q"]))
