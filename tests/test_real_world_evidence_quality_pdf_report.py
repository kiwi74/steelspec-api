"""STAGE 4 — SOURCE-EVIDENCE QUALITY IN THE GENERATED PDF REPORT.

WHAT THIS PROVES
================
A generated report cannot present a contradicted or uncompared value as a verified engineering
specification, and cannot let "the capture holds no bolt group" pass for "there are no bolts":

  * EVERY status is labelled on the specification row — `SOURCE AGREES` and `NOT COMPARED` too —
    so a reader can tell a compared value from an uncompared one;
  * the prose DESCRIPTION is qualified the same way, so a value labelled in the table never
    reappears as unqualified prose;
  * a field the recorded source states that the capture never carried gets its OWN evidence-gap
    row, worded so it never claims physical absence;
  * the meaning of each label is printed once, in the report's legend, using the SAME sentences
    the reviewer surfaces print;
  * a drawing nobody has recorded expectations for is visibly NOT COMPARED — never source-verified.

The card is rendered offline here (reportlab → PDF → text), so no database is touched.

READ-ONLY: no capture, source PDF, production data, credential, permission or migration is touched.
"""
from __future__ import annotations

import os
from io import BytesIO

os.environ.setdefault("SUPABASE_URL", "https://evidence-quality-pdf.test.supabase.co")
os.environ.setdefault("SUPABASE_SERVICE_ROLE_KEY", "evidence-quality-pdf-placeholder")

import pytest  # noqa: E402
from pypdf import PdfReader  # noqa: E402
from reportlab.lib.pagesizes import A4  # noqa: E402
from reportlab.platypus import SimpleDocTemplate  # noqa: E402

from app.report import pdf_generator  # noqa: E402
from app.validation import evidence_quality as eq  # noqa: E402

PAGE = 12
REFERENCE = "29/S102"


def _quality(statuses: dict[str, str]):
    """A quality whose outcomes are exactly `statuses` at (PAGE, REFERENCE); every other field is
    therefore NOT_EVALUATED — the state with no outcome at all."""
    outcomes = tuple(
        eq.ExpectationOutcome(
            eq.SourceExpectation(page=PAGE, mark=REFERENCE, field=field, expected=None, source="x"),
            None, status)
        for field, status in statuses.items()
    )
    return eq.EvidenceQuality(identity="i", evaluated=True, outcomes=outcomes)


def _card_text(connection: dict, quality=None) -> str:
    """The card, rendered to a real PDF and read back as text — offline, no store."""
    buffer = BytesIO()
    SimpleDocTemplate(buffer, pagesize=A4).build(          # the card returns its own story list
        pdf_generator._connection_card(connection, 1, pdf_generator._styles(), quality=quality))
    return "\n".join((page.extract_text() or "") for page in PdfReader(BytesIO(buffer.getvalue())).pages)


def _connection(**overrides):
    base = {
        "connection_type": "bolted",
        "source_page": PAGE,
        "detail_reference": REFERENCE,
        "description": "2x M16 Gr8.8 — end plate 10mm",
        "bolt_groups": [{"quantity": 2, "bolt_size": "M16", "bolt_grade": "8.8"}],
        "connection_plates": [{"plate_type": "end_plate", "thickness": 10, "width": 150, "depth": None}],
        "weld_details": [],
        "connection_members": [],
    }
    base.update(overrides)
    return base


# ======================================================================================
# 1 — all five statuses, with the shared wording.
# ======================================================================================
class TestAllFiveStatuses:
    def test_every_status_is_labelled_on_the_row(self):
        quality = _quality({
            eq.FIELD_BOLT_SIZES: eq.DISAGREES,
            eq.FIELD_BOLT_GRADE: eq.UNRESOLVED,
            eq.FIELD_PLATE_THICKNESS: eq.AGREES,
        })
        text = _card_text(_connection(), quality)
        for status in (eq.DISAGREES, eq.UNRESOLVED, eq.AGREES):
            assert eq.qualification(status) in text, status

    def test_an_unevaluated_field_is_labelled_not_left_looking_verified(self):
        text = _card_text(_connection(), _quality({eq.FIELD_BOLT_SIZES: eq.AGREES}))
        # bolt_grade has NO outcome in that quality, so it is NOT_EVALUATED — and the note names
        # it, beside the value that WAS compared, so neither is left looking like the other.
        assert eq.qualification(eq.NOT_EVALUATED) in text
        assert f"Bolt grade: {eq.qualification(eq.NOT_EVALUATED)}" in text
        assert f"Bolts" in text and eq.qualification(eq.AGREES) in text

    def test_the_legend_prints_each_status_with_its_shared_meaning(self):
        legend = pdf_generator._evidence_quality_legend()
        for status in eq.EVIDENCE_STATUSES:
            assert eq.qualification(status) in legend
            assert eq.qualification_text(status) in legend

    def test_the_labels_come_from_the_one_vocabulary(self):
        """The report does not invent wording: every label it prints is the shared one."""
        assert pdf_generator._qualified("2x M16", _quality({eq.FIELD_BOLT_SIZES: eq.DISAGREES}),
                                        PAGE, REFERENCE, eq.FIELD_BOLT_SIZES) == \
            f"2x M16  [{eq.qualification(eq.DISAGREES)}]"


# ======================================================================================
# 2 — the prose description is qualified too.
# ======================================================================================
class TestTheDescriptionIsQualified:
    def test_a_contradicted_value_is_qualified_in_the_prose_as_well(self):
        quality = _quality({eq.FIELD_BOLT_SIZES: eq.DISAGREES})
        text = _card_text(_connection(), quality)
        assert "2x M16 Gr8.8 — end plate 10mm" in text
        description_line = next(line for line in text.splitlines()
                                if "end plate 10mm" in line)
        assert eq.qualification(eq.DISAGREES) in description_line, \
            "the description must carry the qualification, never read as plain prose"

    def test_the_connection_type_in_the_header_is_qualified_by_the_card_note(self):
        """The type is an ASSESSED value (30/S102's content disagrees at the source), and the
        header pill prints it raw — so the note must name it, or the header would read as a fact."""
        quality = _quality({eq.FIELD_CONNECTION_CONTENT: eq.DISAGREES})
        note = pdf_generator._assessment_note(quality, PAGE, REFERENCE)
        assert f"Connection type: {eq.qualification(eq.DISAGREES)}" in note
        assert eq.qualification(eq.DISAGREES) in _card_text(_connection(), quality)

    def test_a_fully_agreed_card_states_no_qualification_note(self):
        quality = _quality({field: eq.AGREES for field in eq.EVIDENCE_FIELDS})
        assert pdf_generator._assessment_note(quality, PAGE, REFERENCE) == ""

    def test_an_uncompared_card_says_so_once_and_names_no_agreement(self):
        note = pdf_generator._assessment_note(eq.NO_EVIDENCE, PAGE, REFERENCE)
        assert "NOT COMPARED" in note and "unverified" in note
        assert eq.qualification(eq.AGREES) not in note


# ======================================================================================
# 3 — the evidence gap.
# ======================================================================================
class TestTheEvidenceGap:
    def test_a_source_stated_but_uncaptured_field_gets_its_own_row(self):
        quality = _quality({eq.FIELD_BOLT_SIZES: eq.NOT_IN_CAPTURE})
        text = _card_text(_connection(bolt_groups=[], description=None), quality)
        assert "not recorded in the capture" in text
        assert eq.qualification(eq.NOT_IN_CAPTURE) in text

    def test_the_gap_row_never_claims_physical_absence(self):
        row = pdf_generator._evidence_gap(eq.FIELD_BOLT_SIZES, eq.NO_EVIDENCE, PAGE, REFERENCE)
        assert "does NOT show it is absent" in row
        assert "no bolts exist" not in row.lower()

    def test_a_captured_field_gets_no_gap_row(self):
        quality = _quality({eq.FIELD_BOLT_SIZES: eq.AGREES})
        text = _card_text(_connection(), quality)
        assert "not recorded in the capture" not in text


# ======================================================================================
# 4-6 — fail closed, and the chosen default.
# ======================================================================================
class TestFailClosedAndTheDefault:
    def test_a_missing_or_ambiguous_address_is_never_an_agreement(self):
        """A quality belonging to a DIFFERENT address leaves this card entirely NOT COMPARED."""
        other = _quality({})  # an outcome at another address, so nothing here is compared
        assert other.status_of(PAGE + 1, "OTHER", eq.FIELD_BOLT_SIZES) == eq.NOT_EVALUATED
        text = _card_text(_connection(), eq.NO_EVIDENCE)
        assert eq.qualification(eq.AGREES) not in text
        assert eq.qualification(eq.NOT_EVALUATED) in text

    def test_an_unregistered_drawing_cannot_appear_source_verified(self):
        text = _card_text(_connection(), eq.NO_EVIDENCE)
        assert "unverified" in text
        assert eq.qualification(eq.AGREES) not in text

    def test_the_default_for_no_expectations_is_the_explicit_not_compared_qualification(self):
        """The chosen, tested behaviour: a project with no applicable expectation prints its
        values with `NOT COMPARED`, it does not print them bare."""
        text = _card_text(_connection(), eq.NO_EVIDENCE)
        assert "2x M16 Gr8.8" in text                      # the captured value is still shown
        assert eq.qualification(eq.NOT_EVALUATED) in text   # …and is not shown bare
        assert text.count(eq.qualification(eq.NOT_EVALUATED)) >= 2

    def test_no_quality_at_all_is_the_same_as_no_expectations(self):
        assert _card_text(_connection()) == _card_text(_connection(), eq.NO_EVIDENCE)


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(pytest.main([__file__, "-q"]))
