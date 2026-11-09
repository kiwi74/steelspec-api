"""STAGE 4F — DIAGNOSTIC REASONS FOR A NOT_EVALUATED LOOKUP.

WHAT THIS PROVES
================
Every `NOT_EVALUATED` now carries a DIAGNOSTIC saying which failure occurred, derived only from
facts the resolver holds and in a fixed precedence — never from a string's shape and never from a
guessed cause:

  * `NO_EXPECTATION_SET` — the reading was READ and no expectation set matched it;
  * `ADDRESS_NOT_RECORDED` — a set matched, the identity is present, nothing is recorded there;
  * `IDENTITY_MISSING` — the page or reference the lookup needs is absent;
  * `WRONG_FIELD_KIND` — the field is declared for a different kind of address;
  * `EVIDENCE_UNAVAILABLE` — the reading could not be READ at all. This is NEVER reported as
    "no expectation set exists": an unread store establishes nothing.

The five STATUSES are unchanged, a reason is attached ONLY to a failed lookup, and the reason
never turns a failure into an agreement. The diagnostic travels in the same rows the reviewer
HTML/JSON and the PDF already render.

READ-ONLY: no capture, source PDF, production data, credential, permission or migration is touched.
"""
from __future__ import annotations

import os
from types import SimpleNamespace

os.environ.setdefault("SUPABASE_URL", "https://evidence-reasons.test.supabase.co")
os.environ.setdefault("SUPABASE_SERVICE_ROLE_KEY", "evidence-reasons-placeholder")

import pytest  # noqa: E402

from app.accuracy.sarsfield_set import sarsfield_documents  # noqa: E402
from app.production_connection_review import _evidence_quality_rows, _member_evidence_rows  # noqa: E402
from app.production_review_wire import workflow_wire  # noqa: E402
from app.report import pdf_generator  # noqa: E402
from app.review_ui import render  # noqa: E402
from app.validation import evidence_quality as eq  # noqa: E402
from app.validation.evidence_quality_context import (  # noqa: E402
    quality_for_reconstruction,
    source_disagreements_by_package,
)

PROJECT = "P-S"


def _quality(document="structure", drawing="D-S401"):
    return quality_for_reconstruction(
        SimpleNamespace(drawing_id=drawing, project_id=PROJECT,
                        accumulated=SimpleNamespace(pages=sarsfield_documents()[document])),
        project_id=PROJECT)[drawing]


def _alien_quality():
    alien = [{"page_number": 1, "drawing_number": "ZZZ", "revision": "1", "parse_failed": False,
              "raw_members": [], "raw_connections": []}]
    return quality_for_reconstruction(
        SimpleNamespace(drawing_id="D-ZZZ", project_id=PROJECT,
                        accumulated=SimpleNamespace(pages=alien)), project_id=PROJECT)["D-ZZZ"]


CONNECTION = eq.ADDRESS_CONNECTION_DETAIL
MEMBER = eq.ADDRESS_MEMBER_MARK


# ======================================================================================
# 1-4 — the four lookup failures.
# ======================================================================================
class TestTheFourReasons:
    def test_no_applicable_expectation_set(self):
        quality = _alien_quality()
        assert quality.evaluated is False
        assert quality.reason_for(CONNECTION, 1, "anything", eq.FIELD_BOLT_SIZES) == \
            eq.REASON_NO_EXPECTATION_SET

    def test_a_resolved_set_with_no_matching_address(self):
        quality = _quality()
        assert quality.evaluated is True
        assert quality.reason_for(CONNECTION, 99, "29/S102", eq.FIELD_BOLT_SIZES) == \
            eq.REASON_ADDRESS_NOT_RECORDED

    def test_missing_identity(self):
        quality = _quality()
        assert quality.reason_for(CONNECTION, None, "29/S102", eq.FIELD_BOLT_SIZES) == \
            eq.REASON_IDENTITY_MISSING
        assert quality.reason_for(CONNECTION, 12, None, eq.FIELD_BOLT_SIZES) == \
            eq.REASON_IDENTITY_MISSING

    def test_wrong_field_kind(self):
        quality = _quality()
        # bolt_group is declared at a MEMBER mark; asking a CONNECTION address for it is the
        # wrong kind, whatever the page or reference.
        assert quality.reason_for(CONNECTION, 12, "29/S102", eq.FIELD_BOLT_GROUP) == \
            eq.REASON_WRONG_FIELD_KIND
        assert quality.reason_for("NOT_A_KIND", 12, "29/S102", eq.FIELD_BOLT_SIZES) == \
            eq.REASON_WRONG_FIELD_KIND

    def test_a_compared_value_carries_no_reason(self):
        quality = _quality()
        for field, page, reference in ((eq.FIELD_BOLT_SIZES, 12, "29/S102"),
                                       (eq.FIELD_BOLT_SIZES, 12, "21/S101")):
            assert quality.status_for(CONNECTION, page, reference, field) != eq.NOT_EVALUATED
            assert quality.reason_for(CONNECTION, page, reference, field) == eq.REASON_NONE


# ======================================================================================
# 5-6 — the operational failure, and the precedence.
# ======================================================================================
class TestUnavailableAndPrecedence:
    def test_an_unreadable_reading_is_not_reported_as_no_expectations(self):
        quality = eq.UNAVAILABLE_EVIDENCE
        assert quality.evaluated is False and quality.unavailable is True
        assert quality.reason_for(CONNECTION, 5, "X", eq.FIELD_BOLT_SIZES) == \
            eq.REASON_EVIDENCE_UNAVAILABLE
        assert quality.reason_for(CONNECTION, 5, "X", eq.FIELD_BOLT_SIZES) != \
            eq.REASON_NO_EXPECTATION_SET
        # …and the report says so in its own words rather than blaming the drawing.
        note = pdf_generator._assessment_note(quality, 5, "X")
        assert "could not be read" in note
        assert "no recorded comparison exists for this drawing" not in note

    def test_precedence_is_fixed_and_deterministic(self):
        """wrong kind > missing identity > unavailable > no set > not recorded."""
        unavailable = eq.UNAVAILABLE_EVIDENCE
        assert unavailable.reason_for(CONNECTION, None, None, eq.FIELD_BOLT_GROUP) == \
            eq.REASON_WRONG_FIELD_KIND                      # kind beats everything
        assert unavailable.reason_for(CONNECTION, None, "X", eq.FIELD_BOLT_SIZES) == \
            eq.REASON_IDENTITY_MISSING                      # identity beats unavailable
        assert unavailable.reason_for(CONNECTION, 5, "X", eq.FIELD_BOLT_SIZES) == \
            eq.REASON_EVIDENCE_UNAVAILABLE                  # unavailable beats "no set"
        assert eq.NO_EVIDENCE.reason_for(CONNECTION, 5, "X", eq.FIELD_BOLT_SIZES) == \
            eq.REASON_NO_EXPECTATION_SET
        # a set matched and identity present but nothing recorded there wins over nothing else
        assert _quality().reason_for(CONNECTION, 99, "Z", eq.FIELD_BOLT_SIZES) == \
            eq.REASON_ADDRESS_NOT_RECORDED

    def test_a_reason_never_turns_a_failure_into_an_agreement(self):
        for quality, page, reference, field in (
                (eq.NO_EVIDENCE, 5, "X", eq.FIELD_BOLT_SIZES),
                (eq.UNAVAILABLE_EVIDENCE, None, None, eq.FIELD_BOLT_SIZES),
                (_alien_quality(), 1, "X", eq.FIELD_BOLT_SIZES)):
            assert quality.status_for(CONNECTION, page, reference, field) == eq.NOT_EVALUATED
            assert quality.status_for(CONNECTION, page, reference, field) != eq.AGREES
            assert quality.reason_for(CONNECTION, page, reference, field) in eq.REASONS


# ======================================================================================
# 7-8 — separated lookups, identical diagnostics everywhere.
# ======================================================================================
class TestSeparatedAndIdentical:
    def test_connection_and_member_lookups_stay_separated(self):
        fabs = _quality("fabs", "D-FABS")
        assert fabs.reason_for(MEMBER, 34, "041", eq.FIELD_BOLT_GROUP) == eq.REASON_NONE
        assert fabs.reason_for(CONNECTION, 34, "041", eq.FIELD_BOLT_GROUP) == \
            eq.REASON_WRONG_FIELD_KIND

    def _all_surfaces(self, document, drawing, page, reference, field, *, mark=None):
        """The SAME identity/field through the reviewer rows, the wire and the PDF rows."""
        extraction = SimpleNamespace(source_drawing_id=drawing, source_page=page,
                                     detail_reference=reference)
        candidate = SimpleNamespace(review_package_id="RP-1",
                                    package=SimpleNamespace(extraction=extraction))
        reconstruction = SimpleNamespace(
            drawing_id=drawing, project_id=PROJECT,
            accumulated=SimpleNamespace(pages=sarsfield_documents()[document]),
            workflow=SimpleNamespace(collection=SimpleNamespace(candidates=[candidate])))
        conn_rows = _evidence_quality_rows(reconstruction, PROJECT)
        member_rows = _member_evidence_rows(reconstruction, PROJECT)
        from app.production_connection_review import WorkflowReview

        review = WorkflowReview(
            project_id=PROJECT, identity=(), coverage=(), capture_runs=(), reconstructed=None,
            view=None, refusal_code="", refusal_detail="", persisted_code="", persisted_revisions=(),
            persisted_view=None, recorded_field_readings=(), limitations=(),
            evidence_quality=conn_rows, member_evidence=member_rows)
        return conn_rows, member_rows, workflow_wire(review)

    def test_the_reason_is_identical_on_every_surface(self):
        conn_rows, member_rows, wire = self._all_surfaces(
            "structure", "D-S401", 99, "29/S102", eq.FIELD_BOLT_SIZES)
        conn = next(row for row in conn_rows if row[1] == eq.FIELD_BOLT_SIZES)
        assert conn[3] and conn[4] == eq.REASON_ADDRESS_NOT_RECORDED
        json_row = next(r for r in wire["evidence_quality"] if r["field"] == eq.FIELD_BOLT_SIZES)
        assert json_row["reason"] == conn[4]
        # …and the HTML prints it beside the status.
        page = render.render_workflow_review_page(None, evidence_quality=conn_rows)
        assert eq.REASON_ADDRESS_NOT_RECORDED in page

    def test_the_member_reason_matches_on_the_html_and_json(self):
        conn_rows, member_rows, wire = self._all_surfaces(
            "fabs", "D-FABS", 34, "041", eq.FIELD_BOLT_GROUP)
        member = next(row for row in member_rows if row[0] == "041" and row[1] == eq.FIELD_BOLT_GROUP)
        assert member[4] == eq.REASON_NONE          # 041's bolt group IS compared
        json_row = next(r for r in wire["member_evidence"]
                        if r["mark"] == "041" and r["field"] == eq.FIELD_BOLT_GROUP)
        assert json_row["reason"] == member[4]
        # the PDF rows carry the same
        pdf_rows = pdf_generator._member_evidence_rows(
            [{"mark": "041", "source_page": 34, "source_drawing_id": "D-FABS"}],
            lambda _m: _quality("fabs", "D-FABS"))
        assert pdf_rows[0][4] == eq.REASON_NONE

    def test_an_unregistered_drawing_states_the_reason_on_the_pdf_member_row(self):
        pdf_rows = pdf_generator._member_evidence_rows(
            [{"mark": "041", "source_page": 34, "source_drawing_id": "D-ZZZ"}],
            lambda _m: eq.NO_EVIDENCE)
        assert pdf_rows[0][3] == eq.NOT_EVALUATED
        assert pdf_rows[0][4] == eq.REASON_NO_EXPECTATION_SET


# ======================================================================================
# 9-10 — nothing else moved.
# ======================================================================================
class TestNothingElseMoved:
    def test_the_five_statuses_and_their_wording_are_unchanged(self):
        assert eq.EVIDENCE_STATUSES == (eq.AGREES, eq.DISAGREES, eq.UNRESOLVED,
                                        eq.NOT_IN_CAPTURE, eq.NOT_EVALUATED)
        for status in eq.EVIDENCE_STATUSES:
            assert eq.qualification_text(status)
        assert "not a guarantee of engineering correctness" in eq.qualification_text(eq.AGREES)

    def test_the_source_disagreement_gating_is_unchanged(self):
        extraction = SimpleNamespace(source_drawing_id="D-S401", source_page=12,
                                     detail_reference="29/S102")
        candidate = SimpleNamespace(review_package_id="RP-1",
                                    package=SimpleNamespace(extraction=extraction))
        qualities = {"D-S401": _quality()}
        assert source_disagreements_by_package([candidate], qualities) == \
            {"RP-1": ((eq.FIELD_BOLT_SIZES, eq.DISAGREES),)}

    def test_the_assembly_boundary_is_unchanged(self):
        from app.cad_engine.assembly_membership import (
            ASSEMBLY_MEMBERSHIP_UNRESOLVED, MEMBERSHIP_NO_ASSEMBLY_REFERENCE, assembly_membership,
        )

        for mark in ("041", "043"):
            result = assembly_membership(mark, "A006", sarsfield_documents()["fabs"])
            assert result.state == ASSEMBLY_MEMBERSHIP_UNRESOLVED
            assert result.reason == MEMBERSHIP_NO_ASSEMBLY_REFERENCE


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(pytest.main([__file__, "-q"]))
