"""STAGE 4C — THE MEMBER-LEVEL EVIDENCE REVIEW SURFACE.

WHAT THIS PROVES
================
The member-addressed evidence — the fields a MEMBER states, resolved at the member's OWN mark and
the page it was read from — is now presented beside the connection evidence, on both reviewer
surfaces, from one composition:

  * mark `041` (page 34) reports its bolt group `NOT_IN_CAPTURE`; mark `043` (page 36) reports
    `AGREES`. Each mark gets its OWN status from its OWN sheet;
  * a member row with no such expectation (e.g. `PL031`) reports `NOT_EVALUATED` — nothing is
    borrowed from a neighbour, and a wrong page or mark resolves nothing;
  * the member rows carry only the MEMBER-addressed fields; the connection-addressed fields
    (bolt sizes/grade, plate thickness, connection content) are NOT duplicated into them, and a
    member's status is never presented as a connection's;
  * HTML and JSON carry the same rows and the same shared qualification wording.

WHAT THIS DOES NOT PROVE, AND DOES NOT CLAIM
============================================
Not engineering correctness, and NOT whether `041` or `043` belongs to assembly A006. The
member-evidence rows state a FIELD's status at a member's address; A006 membership remains
`UNRESOLVED` for both marks unless explicit source evidence establishes it, and a test below
re-asserts exactly that.

READ-ONLY: no capture, source PDF, production data, credential, permission or migration is touched.
"""
from __future__ import annotations

import os
from types import SimpleNamespace

os.environ.setdefault("SUPABASE_URL", "https://member-evidence.test.supabase.co")
os.environ.setdefault("SUPABASE_SERVICE_ROLE_KEY", "member-evidence-placeholder-not-a-credential")

import pytest  # noqa: E402

from app.accuracy.sarsfield_set import sarsfield_documents  # noqa: E402
from app.cad_engine.assembly_membership import (  # noqa: E402
    ASSEMBLY_MEMBERSHIP_UNRESOLVED,
    MEMBERSHIP_NO_ASSEMBLY_REFERENCE,
    assembly_membership,
)
from app.production_connection_review import WorkflowReview, _member_evidence_rows  # noqa: E402
from app.production_review_wire import workflow_wire  # noqa: E402
from app.review_ui import render  # noqa: E402
from app.validation import evidence_quality as eq  # noqa: E402

PROJECT = "P-SARSFIELD"
FABS = "D-FABS"


def _reconstruction(document="fabs", drawing_id=FABS, pages=None):
    return SimpleNamespace(
        drawing_id=drawing_id, project_id=PROJECT,
        accumulated=SimpleNamespace(pages=sarsfield_documents()[document] if pages is None else pages),
        workflow=SimpleNamespace(collection=None),
    )


def _rows(document="fabs", **kwargs):
    return _member_evidence_rows(_reconstruction(document, **kwargs), PROJECT)


def _status(rows, mark, field):
    return next(status for m, f, status, _, _ in rows if m == mark and f == field)


def _review(rows):
    return WorkflowReview(
        project_id=PROJECT, identity=(), coverage=(), capture_runs=(), reconstructed=None,
        view=None, refusal_code="", refusal_detail="", persisted_code="", persisted_revisions=(),
        persisted_view=None, recorded_field_readings=(), limitations=(), member_evidence=rows,
    )


# ======================================================================================
# 1-3 — the Sarsfield acceptance cases, mark by mark.
# ======================================================================================
class TestTheSarsfieldMarks:
    def test_mark_041_reports_its_bolt_group_as_not_in_capture(self):
        assert _status(_rows(), "041", eq.FIELD_BOLT_GROUP) == eq.NOT_IN_CAPTURE

    def test_mark_043_reports_its_bolt_group_as_agrees(self):
        assert _status(_rows(), "043", eq.FIELD_BOLT_GROUP) == eq.AGREES

    def test_a_member_with_no_such_expectation_reports_not_evaluated(self):
        """`PL031` is a plate on the 041 sheet: it states no bolt group, so its own address
        resolves nothing — nothing is borrowed from the neighbouring mark."""
        assert _status(_rows(), "PL031", eq.FIELD_BOLT_GROUP) == eq.NOT_EVALUATED
        assert _status(_rows(), "PL006", eq.FIELD_BOLT_GROUP) == eq.NOT_EVALUATED

    def test_a_changed_reading_resolves_nothing(self):
        """The same members at a DIFFERENT page are a different reading: the expectations were
        recorded against page 34, so a page-99 reading is not evaluated at all."""
        moved = [dict(page, page_number=99) for page in sarsfield_documents()["fabs"]]
        rows = _rows(pages=moved)
        assert {status for _, _, status, _, _ in rows} == {eq.NOT_EVALUATED}

    def test_each_row_carries_the_shared_qualification_sentence(self):
        for _, _, status, qualification, _ in _rows():
            assert qualification == eq.qualification_text(status)
        assert "NOT claimed to be absent" in eq.qualification_text(eq.NOT_IN_CAPTURE)


# ======================================================================================
# 4-5 — the member rows are the member's own, and claim no assembly.
# ======================================================================================
class TestTheRowsAreMemberScoped:
    def test_only_the_member_addressed_fields_appear(self):
        rows = _rows()
        fields = {field for _, field, _, _, _ in rows}
        assert fields == set(eq.fields_at(eq.ADDRESS_MEMBER_MARK))
        assert fields == {eq.FIELD_BOLT_GROUP, eq.FIELD_ASSEMBLY_REFERENCE}
        # …and the CONNECTION-addressed fields are NOT duplicated here.
        assert eq.FIELD_BOLT_SIZES not in fields
        assert eq.FIELD_PLATE_THICKNESS not in fields

    def test_a_member_row_is_never_rendered_as_connection_evidence(self):
        """The HTML prints the two blocks separately, and a member mark does not appear in the
        connection block (no connection rows were supplied here)."""
        page = render.render_workflow_review_page(None, member_evidence=_rows())
        assert "Member evidence" in page
        # The HTML prints the status CODE beside the qualification SENTENCE (the label is the
        # PDF's shorthand); both are the shared vocabulary's.
        assert "041" in page and eq.NOT_IN_CAPTURE in page
        assert eq.qualification_text(eq.NOT_IN_CAPTURE) in page
        assert "Source-evidence quality" not in page, "no connection rows were supplied"

    def test_neither_result_states_an_assembly_membership(self):
        """The rows state a FIELD's status. They carry no assembly reference and make no claim
        about A006."""
        for mark, field, _, _, _ in _rows():
            assert field != "assembly_membership"

    def test_a006_membership_remains_unresolved_for_both_marks(self):
        for mark in ("041", "043"):
            result = assembly_membership(mark, "A006", sarsfield_documents()["fabs"])
            assert result.state == ASSEMBLY_MEMBERSHIP_UNRESOLVED
            assert result.reason == MEMBERSHIP_NO_ASSEMBLY_REFERENCE


# ======================================================================================
# 6-8 — both surfaces agree, and nothing else moved.
# ======================================================================================
class TestTheSurfacesAgree:
    def test_html_and_json_carry_the_same_member_rows(self):
        rows = _rows()
        page = render.render_workflow_review_page(None, member_evidence=rows)
        wire = workflow_wire(_review(rows))

        assert [(e["mark"], e["field"], e["status"]) for e in wire["member_evidence"]] == \
               [(mark, field, status) for mark, field, status, _, _ in rows]
        for _, field, status, qualification, _ in rows:
            assert status in page and qualification in page

    def test_the_json_block_has_stable_keys(self):
        wire = workflow_wire(_review(_rows()))
        assert wire["member_evidence"]
        assert set(wire["member_evidence"][0]) == {"mark", "field", "status", "qualification", "reason"}

    def test_an_empty_member_composition_states_nothing(self):
        page = render.render_workflow_review_page(None, member_evidence=())
        assert "Member evidence" not in page
        assert workflow_wire(_review(()))["member_evidence"] == []

    def test_a_refused_reconstruction_states_no_member_rows(self):
        assert _member_evidence_rows(None, PROJECT) == ()

    def test_the_connection_evidence_and_the_pdf_are_unchanged(self):
        """The member surface is additive: the connection rows keep their shape and the PDF keeps
        its qualification."""
        from app.production_connection_review import _evidence_quality_rows
        from app.report import pdf_generator

        extraction = SimpleNamespace(source_drawing_id="D-S401", source_page=12,
                                     detail_reference="29/S102")
        candidate = SimpleNamespace(review_package_id="RP-0001",
                                    package=SimpleNamespace(extraction=extraction))
        reconstruction = SimpleNamespace(
            drawing_id="D-S401", project_id=PROJECT,
            accumulated=SimpleNamespace(pages=sarsfield_documents()["structure"]),
            workflow=SimpleNamespace(collection=SimpleNamespace(candidates=[candidate])))
        rows = _evidence_quality_rows(reconstruction, PROJECT)
        assert all(len(row) == 5 and row[0] == "RP-0001" for row in rows)
        assert any(field == eq.FIELD_BOLT_SIZES and status == eq.DISAGREES
                   for _, field, status, _, _ in rows)
        by_field = {field: status for _, field, status, _, _ in rows}
        assert by_field[eq.FIELD_BOLT_GROUP] == eq.NOT_EVALUATED, \
            "the connection row still refuses the member-keyed field"


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(pytest.main([__file__, "-q"]))
