"""N1 — THE MEMBER CONTEXT ON `GET /review`.

WHAT THIS PINS
==============
The review response carries the member context a section-identity decision needs:
one entry per MEMBER MARK the review's own connections reference, taken from the
reconstruction's own `_member_rows` (the first-row-per-mark consolidation the
pipeline uses). The persisted id is carried for the authenticated action; the
display fields are the mark, the drawing token, the catalogue name and the source.

A duplicate mark is represented ONCE — as the selected row — because that is the
only row a decision can address. The sibling is never offered and never invented.

These tests are unit-level over the composition helper and the wire. The genuine
end-to-end reconstruction is exercised by the existing Sarsfield/J63E1 suites.
"""
from __future__ import annotations

from types import SimpleNamespace

from app.production_connection_review import WorkflowReview, _review_members
from app.production_review_wire import workflow_wire


def _item(marks):
    if isinstance(marks, str):
        marks = (marks,)
    return SimpleNamespace(
        extracted=SimpleNamespace(member_references=tuple(marks)),
    )


def _view(review=(), completed=()):
    return SimpleNamespace(
        review_items=tuple(_item(marks) for marks in review),
        completed_items=tuple(_item(marks) for marks in completed),
    )


def _rows():
    return {
        "002": {
            "id": "member-row-002-selected",
            "mark": "002",
            "section_name": None,
            "section_name_raw": "89x6.0SHS",
            "section_family": "SHS",
            "section_resolution": "NONE",
            "length_mm": 2286,
            "grade": "450",
            "review_status": "extracted",
            "source_drawing_id": "drawing-51",
            "source_page": 2,
        },
        "PL001": {
            "id": "member-row-pl001",
            "mark": "PL001",
            "section_name": "250x10FL",
            "section_name_raw": "250X10FL",
            "section_family": "FLAT",
            "section_resolution": "EXACT",
            "length_mm": 210,
            "grade": "300+",
            "review_status": "extracted",
            "source_drawing_id": "drawing-51",
            "source_page": 2,
        },
        "UNREFERENCED": {
            "id": "member-row-other",
            "mark": "UNREFERENCED",
            "section_name": "100x100x6.0SHS",
            "section_name_raw": "100x100x6.0SHS",
            "section_family": "SHS",
            "section_resolution": "EXACT",
            "length_mm": 1000,
        },
    }


def _reconstructed(rows=None):
    return SimpleNamespace(workflow=SimpleNamespace(_member_rows=_rows() if rows is None else rows))


def test_only_members_the_review_references_are_returned():
    members = _review_members(_reconstructed(), _view(("002",), (("PL001",),)))
    assert [member["mark"] for member in members] == ["002", "PL001"]


def test_the_block_carries_the_selected_row_and_the_display_facts():
    members = {member["mark"]: member for member in
               _review_members(_reconstructed(), _view(("002", "PL001")))}
    assert members["002"]["member_id"] == "member-row-002-selected"
    assert members["002"]["section_name_raw"] == "89x6.0SHS"
    assert members["002"]["section_name"] is None
    assert members["002"]["section_resolution"] == "NONE"
    assert members["002"]["source_page"] == 2
    assert members["002"]["is_plate_family"] is False
    assert members["002"]["selected_for_mark"] is True
    assert members["PL001"]["section_name"] == "250x10FL"
    assert members["PL001"]["is_plate_family"] is True


def test_a_duplicate_mark_is_represented_once_as_the_selected_row():
    """The map is the pipeline's own consolidation. A sibling id that is NOT in the
    map is never invented, so the block can only offer the row a decision applies to."""
    members = _review_members(_reconstructed(), _view(("002",)))
    assert len([m for m in members if m["mark"] == "002"]) == 1
    assert members[0]["member_id"] == "member-row-002-selected"
    assert "member-row-002-sibling" not in {m["member_id"] for m in members}


def test_an_unreferenced_member_is_not_in_the_block():
    members = _review_members(_reconstructed(), _view(("002",)))
    assert "UNREFERENCED" not in {member["mark"] for member in members}


def test_the_plate_family_hint_uses_the_pipeline_matcher():
    """An extraction-time family can be stale (the catalogue row did not exist then).
    When the same matcher the pipeline uses is supplied, its answer wins."""
    rows = _rows()
    rows["PL001"] = {**rows["PL001"], "section_family": None}
    reconstructed = _reconstructed(rows)

    class _Matcher:
        def match(self, token):
            return {"250X10FL": {"family": "FLAT"}}.get((token or "").strip().upper())

    without = {m["mark"]: m for m in _review_members(reconstructed, _view(("PL001",)))}
    assert without["PL001"]["is_plate_family"] is False  # the recorded fact is absent
    with_matcher = {m["mark"]: m for m in
                    _review_members(reconstructed, _view(("PL001",)), _Matcher())}
    assert with_matcher["PL001"]["is_plate_family"] is True
    assert with_matcher["PL001"]["section_family"] is None  # the recorded fact is unchanged


def test_a_refused_or_absent_reconstruction_states_no_members():
    assert _review_members(None, None) == ()
    assert _review_members(SimpleNamespace(workflow=None), _view(("002",))) == ()
    assert _review_members(_reconstructed({}), _view(("002",))) == ()


def test_the_wire_carries_the_block_and_defaults_to_empty():
    review = WorkflowReview(
        project_id="project-1",
        identity=(),
        coverage=(),
        capture_runs=(),
        reconstructed=None,
        view=None,
        refusal_code="",
        refusal_detail="",
        persisted_code="REVIEW_STATE_RECORDED",
        persisted_revisions=(),
        persisted_view=None,
        recorded_field_readings=(),
        limitations=(),
        members=(
            {
                "member_id": "member-row-002-selected",
                "mark": "002",
                "section_name_raw": "89x6.0SHS",
                "selected_for_mark": True,
            },
        ),
    )
    assert workflow_wire(review, members=review.members)["members"] == [
        {
            "member_id": "member-row-002-selected",
            "mark": "002",
            "section_name_raw": "89x6.0SHS",
            "selected_for_mark": True,
        },
    ]
    assert workflow_wire(review)["members"] == []
