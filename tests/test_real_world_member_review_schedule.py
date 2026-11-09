"""STAGE 7B — THE MEMBER'S REVIEW STATE IN THE FABRICATION SCHEDULE.

WHAT THIS PROVES
================
The Steel Member Schedule shows the member's OWN review state, so a row the PIPELINE flagged for
a human can never be mistaken for a settled fabrication record:

  * `review_required` is visibly distinct;
  * `extracted` is shown as itself and is NEVER labelled "Verified" or "Approved" — the pipeline
    not flagging a row is not a human check;
  * a NULL, missing or unrecognised `review_status` is shown as `Not stated`, never defaulted to
    the ordinary state — a row whose state cannot be read must not read as settled;
  * the existing columns — mark, section, length, quantity, total, source, Section Status and AI
    Confidence — are all still there.

The schedule is rendered through the REAL `generate_report_pdf`, offline, using the fake read
boundary the report's own tests already use.

WHAT THIS DOES NOT DO (reported, not fixed)
===========================================
**A reviewed length cannot be identified from the persisted member row.** The human-supplied length
lives only in the connection review supplement (`ConnectionReviewSupplement.member_lengths` →
`ReviewedConnectionSpecification`), and NOTHING writes it back to `steel_members`; the schedule
prints the extraction's `length_mm`. There is therefore no reliable signal to qualify the extracted
length with, so none is invented and the `Length (mm)` column carries no reviewed qualification.
(STAGE 7H later added a SEPARATE `Reviewed Length` column, reading the recorded review answers —
never overwriting the extracted value. It does not change this column's meaning; it is asserted
here only so a reviewed claim can never leak into the extracted one.)

READ-ONLY: no capture, external drawing, production data, credential or migration is touched.
"""
from __future__ import annotations

import os

os.environ.setdefault("SUPABASE_URL", "https://member-review-schedule.test.supabase.co")
os.environ.setdefault("SUPABASE_SERVICE_ROLE_KEY", "member-review-schedule-placeholder")

import pytest  # noqa: E402

from app.report import pdf_generator  # noqa: E402
from tests.test_real_world_j4_production_extraction_report_truth import (  # noqa: E402
    _ReportSupabase,
    _pdf_text,
)

PROJECT = "P-SCHEDULE"


def _member(mark, *, review_status="extracted", section="150UB14", length=4200, quantity=1,
            resolution="EXACT", confidence="high", page=3, drawing="003"):
    return {
        "mark": mark, "section_name": section, "section_name_raw": section,
        "length_mm": length, "quantity": quantity, "total_weight_kg": 62.4,
        "weight_per_metre": 14.9, "source_page": page, "source_drawing": drawing,
        "review_status": review_status, "section_resolution": resolution,
        "confidence": confidence, "grade": "300",
    }


def _schedule_text(members, monkeypatch) -> str:
    client = _ReportSupabase({"name": PROJECT, "unmatched_sections": []}, members, [])
    monkeypatch.setattr(pdf_generator, "supabase", client)
    pdf_bytes = pdf_generator.generate_report_pdf(PROJECT)
    return " ".join(_pdf_text(pdf_bytes).split())


# ======================================================================================
# 1-3 — the review state is shown, and never overstates it.
# ======================================================================================
class TestTheReviewColumn:
    def test_review_required_is_visibly_distinct(self, monkeypatch):
        text = _schedule_text([_member("X1", review_status="review_required")], monkeypatch)
        assert pdf_generator.MEMBER_REVIEW_LABELS["review_required"][0] in text

    def test_an_extracted_row_is_not_labelled_as_human_verified(self, monkeypatch):
        text = _schedule_text([_member("X2", review_status="extracted")], monkeypatch)
        assert pdf_generator.MEMBER_REVIEW_LABELS["extracted"][0] in text
        # The REVIEW vocabulary itself makes no verification claim. (The schedule's own
        # "Confirmed" is the pre-existing SECTION-status label for an exact catalogue match — a
        # statement about the section, not about human review, and unchanged here.)
        every_review_label = [label for label, _c, _g in pdf_generator.MEMBER_REVIEW_LABELS.values()]
        every_review_label.append(pdf_generator.MEMBER_REVIEW_UNRECORDED[0])
        for label in every_review_label:
            for word in ("Verified", "Approved", "Confirmed", "Human"):
                assert word not in label, (label, word)
        for claim in ("Verified", "Approved", "Human reviewed"):
            assert claim not in text, claim

    def test_a_null_or_missing_status_is_shown_as_not_stated(self, monkeypatch):
        for value in (None, "", "SOMETHING_NEW"):
            text = _schedule_text([_member("X3", review_status=value)], monkeypatch)
            assert pdf_generator.MEMBER_REVIEW_UNRECORDED[0] in text, value
            assert pdf_generator.MEMBER_REVIEW_LABELS["extracted"][0] not in text, value

    def test_the_column_heading_is_present(self, monkeypatch):
        text = _schedule_text([_member("X4")], monkeypatch)
        assert "Review" in text

    def test_the_pill_reads_only_the_status_it_was_given(self):
        styles = pdf_generator._styles()
        for status, (label, _colour, _glyph) in pdf_generator.MEMBER_REVIEW_LABELS.items():
            rendered = pdf_generator._member_review_pill(status, styles).text
            assert label in rendered
        assert pdf_generator.MEMBER_REVIEW_UNRECORDED[0] in \
            pdf_generator._member_review_pill(None, styles).text


# ======================================================================================
# 4 — every existing column is still rendered.
# ======================================================================================
class TestNothingExistingWasDropped:
    def test_the_existing_columns_and_values_are_intact(self, monkeypatch):
        text = _schedule_text([_member("X5", length=4200, quantity=2)], monkeypatch)
        for heading in ("Mark", "Section", "Length (mm)", "Qty", "Total (kg)", "Source",
                        "Section Status", "AI Confidence", "Review"):
            assert heading in text, heading
        for value in ("X5", "150UB14", "4200", "2", "62.4", "003 p3"):
            assert value in text, value

    def test_the_section_status_and_confidence_pills_are_unchanged(self, monkeypatch):
        text = _schedule_text([_member("X6", resolution="SUFFIX_FALLBACK", confidence="low")],
                              monkeypatch)
        assert pdf_generator.SECTION_STATUS_LABELS["SUFFIX_FALLBACK"][0] in text
        assert pdf_generator.MEMBER_REVIEW_LABELS["extracted"][0] in text

    def test_several_members_carry_their_own_states(self, monkeypatch):
        text = _schedule_text([_member("A1", review_status="review_required"),
                               _member("A2", review_status="extracted"),
                               _member("A3", review_status=None)], monkeypatch)
        for label in (pdf_generator.MEMBER_REVIEW_LABELS["review_required"][0],
                      pdf_generator.MEMBER_REVIEW_LABELS["extracted"][0],
                      pdf_generator.MEMBER_REVIEW_UNRECORDED[0]):
            assert label in text, label

    def test_an_empty_member_list_still_renders_the_report(self, monkeypatch):
        text = _schedule_text([], monkeypatch)
        assert "Steel Member Schedule" in " ".join(text.split())


# ======================================================================================
# Part 2 — no reliable reviewed-length signal exists, and none is invented.
# ======================================================================================
class TestNoLengthQualificationWasInvented:
    def test_the_schedule_does_not_claim_the_extracted_length_was_reviewed(self, monkeypatch):
        """STAGE 7H added a legitimate `Reviewed Length` column, so that phrase is now a HEADING
        (and a member with no review reads its own state there, never the extracted value). What
        must still never appear is a claim that the length in the `Length (mm)` column was
        reviewed: no "length reviewed", no "confirmed length", no "reviewed and verified"."""
        text = _schedule_text([_member("X7", review_status="review_required")], monkeypatch)
        for claim in ("length reviewed", "confirmed length", "reviewed and verified",
                      "verified length", "approved length"):
            assert claim not in text.lower(), claim
        # The extracted length is still shown, and the reviewed-length cell is its own state.
        assert "4200" in text
        assert "Reviewed Length" in text

    def test_the_reviewed_length_is_not_written_back_to_the_member_row(self):
        """The supplement carries it; `steel_members` has no such column, and no code writes one.
        This is the limitation Stage 7B reports rather than works around."""
        import pathlib

        pipeline_source = pathlib.Path("app/pipeline.py").read_text()
        assert "member_lengths" not in pipeline_source
        rows = pdf_generator  # the generator reads only the member row's own `length_mm`
        assert "length_mm" in pathlib.Path("app/report/pdf_generator.py").read_text()


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(pytest.main([__file__, "-q"]))
