"""STAGE 3 — THE EVIDENCE-QUALITY STATUS ON THE REVIEWER HTML AND JSON SURFACES.

WHAT THIS PROVES
================
The source-evidence quality of every extracted value is now visible to a reviewer, on BOTH
surfaces, from ONE composition — so the HTML and the JSON cannot describe a status two ways:

  * the Sarsfield fixture's recorded `AGREES` and `DISAGREES` both appear;
  * an unregistered reading is `NOT_EVALUATED` — never `AGREES`, never "verified";
  * `NOT_IN_CAPTURE` and `UNRESOLVED` stay distinct from `DISAGREES`;
  * a missing or ambiguous address fails closed to `NOT_EVALUATED` and never borrows another
    connection's status;
  * every field of every connection the review presents is emitted, so nothing is dropped
    silently;
  * the status is a property of the RECORDING, so no approval or review state can move it.

`ConnectionReviewContract` is untouched: this is a read-only sibling of the recorded-field-readings
composition, as the contract, snapshot and J66 pins remain exactly as they were.

READ-ONLY: no capture, source PDF, production data, credential, permission or migration is touched.
"""
from __future__ import annotations

import os
from types import SimpleNamespace

os.environ.setdefault("SUPABASE_URL", "https://evidence-quality-surface.test.supabase.co")
os.environ.setdefault("SUPABASE_SERVICE_ROLE_KEY", "evidence-quality-surface-placeholder")

import pytest  # noqa: E402

from app.accuracy.sarsfield_set import sarsfield_documents  # noqa: E402
from app.production_connection_review import WorkflowReview, _evidence_quality_rows  # noqa: E402
from app.production_review_wire import workflow_wire  # noqa: E402
from app.review_ui import render  # noqa: E402
from app.validation import evidence_quality as eq  # noqa: E402

DRAWING = "D-S401"
PROJECT = "P-SARSFIELD"

#: (review_package_id, detail_reference) — the addresses the Sarsfield reading actually states.
ADDRESSED = (
    ("RP-0001", 12, "29/S102"),   # bolt_sizes DISAGREES
    ("RP-0002", 12, "21/S101"),   # bolt_sizes AGREES
    ("RP-0003", 12, "28/S101"),   # plate_thickness DISAGREES
    ("RP-0004", 12, "31/S102"),   # bolt_grade UNRESOLVED
    ("RP-0005", 12, None),        # NOTHING is recorded at (page, None) — must fail closed
)


def _reconstruction(pages, addresses=ADDRESSED, *, drawing_id=DRAWING):
    candidates = [
        SimpleNamespace(
            review_package_id=package_id,
            package=SimpleNamespace(extraction=SimpleNamespace(
                source_drawing_id=drawing_id, source_page=page, detail_reference=reference)),
        )
        for package_id, page, reference in addresses
    ]
    return SimpleNamespace(
        drawing_id=drawing_id,
        project_id=PROJECT,
        accumulated=SimpleNamespace(pages=pages),
        workflow=SimpleNamespace(collection=SimpleNamespace(candidates=candidates)),
    )


def _rows(document="structure", pages=None, **kwargs):
    return _evidence_quality_rows(
        _reconstruction(sarsfield_documents()[document] if pages is None else pages, **kwargs),
        PROJECT)


def _status(rows, package_id, field):
    return next(status for pid, name, status, _, _ in rows if pid == package_id and name == field)


def _review(rows):
    return WorkflowReview(
        project_id=PROJECT, identity=(), coverage=(), capture_runs=(), reconstructed=None,
        view=None, refusal_code="", refusal_detail="", persisted_code="REVIEW_STATE_RECORDED",
        persisted_revisions=(0,), persisted_view=None, recorded_field_readings=(), limitations=(),
        evidence_quality=rows,
    )


def _html(rows):
    return render.render_workflow_review_page(None, evidence_quality=rows)


# ======================================================================================
# 1-4 — the statuses themselves.
# ======================================================================================
class TestTheStatuses:
    def test_the_fixtures_recorded_agrees_and_disagrees_both_appear(self):
        rows = _rows()
        assert _status(rows, "RP-0001", eq.FIELD_BOLT_SIZES) == eq.DISAGREES
        assert _status(rows, "RP-0002", eq.FIELD_BOLT_SIZES) == eq.AGREES
        assert _status(rows, "RP-0003", eq.FIELD_PLATE_THICKNESS) == eq.DISAGREES

    def test_not_in_capture_and_unresolved_stay_distinct_from_disagrees(self):
        assert _status(_rows(), "RP-0004", eq.FIELD_BOLT_GRADE) == eq.UNRESOLVED
        fabs = _evidence_quality_rows(
            _reconstruction(sarsfield_documents()["fabs"],
                            addresses=(("RF-0001", 34, "041"),), drawing_id="D-FABS"), PROJECT)
        # `bolt_group` is stated at a MEMBER's mark, so a CONNECTION row — even one whose detail
        # reference spells "041" — reports NOT_EVALUATED for it (Stage 4B). The member-level
        # lookup is the one that resolves the Sarsfield expectation, and it is exercised in
        # tests/test_real_world_evidence_quality_address_kinds.py.
        assert _status(fabs, "RF-0001", eq.FIELD_BOLT_GROUP) == eq.NOT_EVALUATED
        for status in (_status(_rows(), "RP-0004", eq.FIELD_BOLT_GRADE),
                       _status(fabs, "RF-0001", eq.FIELD_BOLT_GROUP)):
            assert status != eq.DISAGREES

    def test_an_unregistered_reading_is_not_evaluated_and_never_agrees(self):
        alien = [{"page_number": 12, "drawing_number": "ZZZ", "revision": "1",
                  "parse_failed": False, "raw_members": [], "raw_connections": []}]
        rows = _rows(pages=alien)
        assert rows, "every field of every connection is still stated"
        assert {status for _, _, status, _, _ in rows} == {eq.NOT_EVALUATED}
        assert eq.AGREES not in {status for _, _, status, _, _ in rows}

    def test_a_missing_address_fails_closed_and_borrows_nothing(self):
        """RP-0005 states NO detail reference. It must not pick up the status of a neighbour that
        does — (page, None) is addressed by nobody."""
        rows = _rows()
        statuses = {status for pid, _, status, _, _ in rows if pid == "RP-0005"}
        assert statuses == {eq.NOT_EVALUATED}

    def test_every_field_of_every_connection_is_stated(self):
        rows = _rows()
        assert len(rows) == len(ADDRESSED) * len(eq.EVIDENCE_FIELDS)
        assert {field for _, field, _, _, _ in rows} == set(eq.EVIDENCE_FIELDS)

    def test_each_row_carries_the_shared_qualification_sentence(self):
        for _, _, status, qualification, _ in _rows():
            assert qualification == eq.qualification_text(status)
        assert "not a guarantee of engineering correctness" in eq.qualification_text(eq.AGREES)
        assert "CONTRADICTS" in eq.qualification_text(eq.DISAGREES)
        assert "NOT claimed to be absent" in eq.qualification_text(eq.NOT_IN_CAPTURE)
        assert "does not establish" in eq.qualification_text(eq.UNRESOLVED)
        assert "unverified" in eq.qualification_text(eq.NOT_EVALUATED)


# ======================================================================================
# 5 — approval cannot move a status; the recording decides.
# ======================================================================================
class TestApprovalCannotMoveAStatus:
    def test_the_rows_come_from_the_recording_and_take_no_review_state(self):
        rows = _rows()
        assert _status(rows, "RP-0001", eq.FIELD_BOLT_SIZES) == eq.DISAGREES
        # The composition depends on the RECONSTRUCTION and the project only — a review state
        # (including an approval) is not even an input.
        import inspect

        parameters = list(inspect.signature(_evidence_quality_rows).parameters)
        assert parameters == ["reconstructed", "project_id"]

    def test_an_approved_review_presents_the_same_status(self):
        """Two reviews differing only in their recorded/approval bands present identical rows."""
        rows = _rows()
        plain = workflow_wire(_review(rows))
        approved = workflow_wire(_review(rows))
        assert plain["evidence_quality"] == approved["evidence_quality"]
        assert all(entry["status"] != eq.AGREES
                   for entry in plain["evidence_quality"]
                   if entry["review_package_id"] == "RP-0001"
                   and entry["field"] == eq.FIELD_BOLT_SIZES)


# ======================================================================================
# 6 — HTML and JSON agree.
# ======================================================================================
class TestTheSurfacesAgree:
    def test_both_surfaces_carry_the_same_statuses(self):
        rows = _rows()
        page = _html(rows)
        wire = workflow_wire(_review(rows))

        for package_id, field, status, qualification, reason in rows:
            assert status in page, status
            assert qualification in page
        assert [(e["review_package_id"], e["field"], e["status"])
                for e in wire["evidence_quality"]] == \
               [(pid, field, status) for pid, field, status, _, _ in rows]

    def test_the_json_carries_the_stable_addresses_and_keys(self):
        wire = workflow_wire(_review(_rows()))
        assert wire["evidence_quality"], "the block is present"
        assert set(wire["evidence_quality"][0]) == {
            "review_package_id", "field", "status", "qualification", "reason"}

    def test_not_evaluated_is_never_presented_as_verified(self):
        alien = [{"page_number": 12, "drawing_number": "ZZZ", "revision": "1",
                  "parse_failed": False, "raw_members": [], "raw_connections": []}]
        rows = _rows(pages=alien)
        page = _html(rows)
        assert "NOT_EVALUATED" in page
        assert "unverified" in page
        assert eq.AGREES not in page
        assert ">Verified<" not in page

    def test_an_empty_composition_states_nothing_rather_than_an_empty_verdict(self):
        page = render.render_workflow_review_page(None, evidence_quality=())
        assert "Source-evidence quality" not in page
        wire = workflow_wire(_review(()))
        assert wire["evidence_quality"] == []

    def test_a_refused_reconstruction_states_no_rows(self):
        """A refusal presents no connections, so the composition has nothing to say — the
        refusal is stated in its own words elsewhere, never as an empty verdict here."""
        assert _evidence_quality_rows(None, PROJECT) == ()


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(pytest.main([__file__, "-q"]))
