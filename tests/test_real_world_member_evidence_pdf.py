"""STAGE 4D — MEMBER-LEVEL EVIDENCE IN THE GENERATED PDF REPORT.

WHAT THIS PROVES
================
The PDF report presents the member-addressed evidence in its OWN section, from the SAME rows and
the SAME vocabulary the reviewer surfaces use:

  * mark `041` (page 34) renders its bolt group `NOT IN CAPTURE`; mark `043` (page 36) renders
    `SOURCE AGREES` — each from its own sheet, at its own page;
  * the section names NO connection: a member mark is not a connection reference, and a member's
    status is never presented as a connection's;
  * every Status is the shared LABEL, whose meaning is the shared sentence in the report's
    Source-evidence quality legend;
  * a wrong mark, a wrong page or a missing page resolves to `NOT COMPARED`; a member row with no
    mark carries no identity and is skipped rather than given one;
  * no member-to-assembly relationship is inferred — `041` and `043` stay `UNRESOLVED` for A006;
  * there is no section at all when there are no rows, and an unregistered drawing reads
    `NOT COMPARED` rather than bare.

The section is rendered offline here (reportlab → PDF → text), so no database is touched.

READ-ONLY: no capture, source PDF, production data, credential, permission or migration is touched.
"""
from __future__ import annotations

import os
from io import BytesIO

os.environ.setdefault("SUPABASE_URL", "https://member-evidence-pdf.test.supabase.co")
os.environ.setdefault("SUPABASE_SERVICE_ROLE_KEY", "member-evidence-pdf-placeholder")

import pytest  # noqa: E402
from pypdf import PdfReader  # noqa: E402
from reportlab.lib.pagesizes import A4  # noqa: E402
from reportlab.platypus import SimpleDocTemplate  # noqa: E402

from app.accuracy.sarsfield_set import sarsfield_documents  # noqa: E402
from app.cad_engine.assembly_membership import (  # noqa: E402
    ASSEMBLY_MEMBERSHIP_UNRESOLVED,
    MEMBERSHIP_NO_ASSEMBLY_REFERENCE,
    assembly_membership,
)
from app.report import pdf_generator  # noqa: E402
from app.validation import evidence_quality as eq  # noqa: E402
from app.validation.source_expectation_registry import evidence_quality_for  # noqa: E402

FABS_QUALITY = evidence_quality_for(sarsfield_documents()["fabs"])
NO_QUALITY = eq.NO_EVIDENCE


def _rows(members, quality=FABS_QUALITY):
    return pdf_generator._member_evidence_rows(members, lambda _member: quality)


def _member(mark, page, *, drawing="D"):
    return {"mark": mark, "source_page": page, "source_drawing_id": drawing}


def _section_text(rows) -> str:
    """The MEMBER EVIDENCE section, rendered to a real PDF and read back as text — offline."""
    flowables = pdf_generator._member_evidence_section(rows, pdf_generator._styles())
    if not flowables:
        return ""
    buffer = BytesIO()
    SimpleDocTemplate(buffer, pagesize=A4).build(flowables)
    text = "\n".join((page.extract_text() or "") for page in PdfReader(BytesIO(buffer.getvalue())).pages)
    # reportlab wraps cells; compare on collapsed whitespace so a label split across two
    # lines still reads as the one label it is.
    return " ".join(text.split())


# ======================================================================================
# 1-4 — the Sarsfield marks, in the section, in the shared wording.
# ======================================================================================
class TestTheSarsfieldMarksInTheReport:
    def test_mark_041_page_34_renders_its_bolt_group_as_not_in_capture(self):
        text = _section_text(_rows([_member("041", 34)]))
        assert "041" in text and "34" in text
        assert "Bolt group" in text
        assert eq.qualification(eq.NOT_IN_CAPTURE) in text

    def test_mark_043_page_36_renders_its_bolt_group_as_agrees(self):
        text = _section_text(_rows([_member("043", 36)]))
        assert "043" in text and "36" in text
        assert eq.qualification(eq.AGREES) in text

    def test_both_marks_together_carry_their_own_statuses(self):
        rows = _rows([_member("041", 34), _member("043", 36)])
        by_mark = {(mark, field): status for mark, _, field, status, _ in rows}
        assert by_mark[("041", eq.FIELD_BOLT_GROUP)] == eq.NOT_IN_CAPTURE
        assert by_mark[("043", eq.FIELD_BOLT_GROUP)] == eq.AGREES

    def test_the_section_is_identified_as_member_level_and_names_no_connection(self):
        text = _section_text(_rows([_member("041", 34)]))
        assert "Member Evidence" in text
        assert "member's OWN fields" in text
        assert "Connection" not in text, "a member mark is never a connection reference"

    def test_the_status_labels_are_the_shared_vocabulary(self):
        rows = _rows([_member("041", 34), _member("043", 36)])
        text = _section_text(rows)
        for _, _, _, status, _ in rows:
            assert eq.qualification(status) in text, status
        # …and the MEANINGS are the report's legend, not a second wording.
        legend = pdf_generator._evidence_quality_legend()
        for status in eq.EVIDENCE_STATUSES:
            assert eq.qualification_text(status) in legend

    def test_only_the_member_addressed_fields_are_tabulated(self):
        rows = _rows([_member("041", 34)])
        assert {field for _, _, field, _, _ in rows} == set(eq.fields_at(eq.ADDRESS_MEMBER_MARK))
        assert eq.FIELD_BOLT_SIZES not in {field for _, _, field, _, _ in rows}


# ======================================================================================
# 5-6 — identity boundaries fail closed.
# ======================================================================================
class TestIdentityFailsClosed:
    def test_a_wrong_mark_or_page_inherits_nothing(self):
        by_key = {(mark, field): status
                  for mark, _, field, status, _ in _rows([_member("999", 34), _member("041", 99)])}
        assert by_key[("999", eq.FIELD_BOLT_GROUP)] == eq.NOT_EVALUATED
        assert by_key[("041", eq.FIELD_BOLT_GROUP)] == eq.NOT_EVALUATED

    def test_a_member_with_no_mark_is_skipped_rather_than_given_one(self):
        rows = _rows([_member("", 34), _member("   ", 34), _member(None, 34)])
        assert rows == ()

    def test_a_missing_source_page_resolves_nothing(self):
        by_key = {(mark, field): status
                  for mark, _, field, status, _ in _rows([_member("041", None)])}
        assert by_key[("041", eq.FIELD_BOLT_GROUP)] == eq.NOT_EVALUATED

    def test_an_unregistered_drawing_is_visibly_unverified(self):
        text = _section_text(_rows([_member("041", 34)], quality=NO_QUALITY))
        assert eq.qualification(eq.NOT_EVALUATED) in text
        assert eq.qualification(eq.AGREES) not in text


# ======================================================================================
# 7-8 — no assembly claim, and no empty section.
# ======================================================================================
class TestNoAssemblyClaimAndNoEmptySection:
    def test_no_member_to_assembly_relationship_is_inferred(self):
        for mark in ("041", "043"):
            result = assembly_membership(mark, "A006", sarsfield_documents()["fabs"])
            assert result.state == ASSEMBLY_MEMBERSHIP_UNRESOLVED
            assert result.reason == MEMBERSHIP_NO_ASSEMBLY_REFERENCE
        text = _section_text(_rows([_member("041", 34), _member("043", 36)]))
        assert "A006" not in text
        assert "assembly membership" not in text.lower()

    def test_no_rows_means_no_section(self):
        assert pdf_generator._member_evidence_section((), pdf_generator._styles()) == []
        assert _section_text(()) == ""


# ======================================================================================
# 9-10 — the accepted Stage 4 behaviour is unchanged.
# ======================================================================================
class TestTheAcceptedStageFourIsUnchanged:
    def test_the_specification_row_qualification_is_unchanged(self):
        quality = eq.EvidenceQuality(
            identity="i", evaluated=True,
            outcomes=(eq.ExpectationOutcome(
                eq.SourceExpectation(page=12, mark="29/S102", field=eq.FIELD_BOLT_SIZES,
                                     expected=None, source="x"), None, eq.DISAGREES),))
        assert pdf_generator._qualified("2× M16 Gr8.8", quality, 12, "29/S102",
                                        eq.FIELD_BOLT_SIZES) == \
            f"2× M16 Gr8.8  [{eq.qualification(eq.DISAGREES)}]"

    def test_the_evidence_gap_row_is_unchanged(self):
        gap = pdf_generator._evidence_gap(eq.FIELD_BOLT_SIZES, NO_QUALITY, 12, "29/S102")
        assert "does NOT show it is absent" in gap
        assert eq.qualification(eq.NOT_IN_CAPTURE) in gap

    def test_the_legend_still_carries_all_five_meanings(self):
        legend = pdf_generator._evidence_quality_legend()
        for status in eq.EVIDENCE_STATUSES:
            assert eq.qualification(status) in legend
            assert eq.qualification_text(status) in legend


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(pytest.main([__file__, "-q"]))
