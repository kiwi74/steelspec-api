"""J63H1 — THE ACCURACY SCORECARD, on the Selby Square drawing set.

WHAT THIS PROVES — AND WHAT IT DELIBERATELY DOES NOT
====================================================
The scorecard compares every value a drawing STATES against what the extraction ACTUALLY recorded
(`app/accuracy/scorecard.py` over `app/accuracy/selby_set.py`), and this file holds the result
still: the pinned statuses below fail the moment a previously-agreeing source-backed value starts
disagreeing, and the ambiguity assertions fail the moment an unresolved source is scored as a pass.

SOFTWARE SUCCESS IS NOT ENGINEERING ACCURACY. One class asserts the scorecard RAN and produced one
outcome per expectation — that is a test result. The counts themselves (how many values agreed)
are REPORTED, never asserted to be perfect: a DISAGREES is a finding, not a test failure, and there
is deliberately no assertion that the agreement count is any particular number beyond the pinning.
"""
from __future__ import annotations

import dataclasses
import datetime
import os
from pathlib import Path

os.environ.setdefault("SUPABASE_URL", "https://accuracy-scorecard.test.supabase.co")
os.environ.setdefault("SUPABASE_SERVICE_ROLE_KEY", "accuracy-scorecard-placeholder-not-a-credential")

import cadquery as cq  # noqa: E402
import pytest  # noqa: E402
from pypdf import PdfReader  # noqa: E402

from app.accuracy import selby_set  # noqa: E402
from app.accuracy.scorecard import (  # noqa: E402
    AGREES,
    DISAGREES,
    NOT_IN_CAPTURE,
    STATUSES,
    UNRESOLVED,
    FIELD_DRAWING_NUMBER,
    FIELD_HOLE_COUNT,
    FIELD_HOLE_DIAMETER_MM,
    FIELD_HOLE_PATTERN,
    FIELD_LENGTH_MM,
    FIELD_SECTION_IDENTITY,
    SourceExpectation,
    evaluate,
)
from app.cad_engine.connections import build_end_plate_with_holes  # noqa: E402
from app.cad_engine.plate_hole_detail import PlateHoleDetail, resolve_hole_placement  # noqa: E402
from app.drawing_generator.interface import generate_component_plate_detail_pdf  # noqa: E402
from app.validation import hole_callouts  # noqa: E402
from app.validation.hole_callouts import (  # noqa: E402
    STATUS_AMBIGUOUS,
    STATUS_CAPTURED,
    STATUS_MISSING,
    hole_evidence_for,
)

#: The pinned result of the scorecard over the fixtures as they stand. A change to the extraction,
#: the catalogue, or an expectation that moves any (page, mark, field) between these sets FAILS the
#: corresponding test below — which is the point: a source-backed value cannot silently regress.
PINNED = {
    AGREES: frozenset({
        (1, "001", "section"), (1, "001", "length_mm"), (1, "001", "quantity"),
        (1, "PL028", "section"), (1, "PL028", "length_mm"), (1, "PL028", "quantity"),
        (1, "", "drawing_number"), (1, "", "revision"), (1, "", "material"),
        (2, "002", "section"), (2, "PL027", "section"), (2, "PL029", "section"),
        (2, "", "drawing_number"), (2, "", "revision"), (2, "", "material"),
        (3, "003", "section"), (3, "PL002", "section"), (3, "PL002", "length_mm"),
        (3, "PL002", "quantity"), (3, "PL030", "section"),
        (3, "", "drawing_number"), (3, "", "revision"), (3, "", "material"),
        (4, "004", "section"), (4, "PL031", "section"),
        (4, "", "drawing_number"), (4, "", "revision"),
        (5, "005", "section"), (5, "PL008", "section"), (5, "PL008", "length_mm"),
        (5, "PL008", "quantity"), (5, "PL018", "section"), (5, "PL032", "section"),
        (5, "PL025", "section"), (5, "CL004", "section"),
        (5, "", "drawing_number"), (5, "", "revision"), (5, "", "material"),
        (8, "008", "section"), (8, "PL008", "section"), (8, "PL008", "length_mm"),
        (8, "", "drawing_number"), (8, "", "revision"), (8, "", "material"),
        (32, "032", "section"), (32, "032", "length_mm"), (32, "032", "quantity"),
        (32, "", "drawing_number"),
        # the plate hole evidence the extraction already holds, now read (J63I1)
        (5, "PL008", "hole_diameter_mm"),
    }),
    DISAGREES: frozenset({(13, "", "drawing_number"), (15, "", "drawing_number")}),
    UNRESOLVED: frozenset({
        (1, "PL028", "hole_pattern"), (2, "002", "section_identity"),
        (3, "PL002", "hole_diameter_mm"),      # the capture's bare '18' claims no diameter
        (5, "005", "section_identity"), (8, "008", "section_identity"), (8, "008", "length_mm"),
    }),
    NOT_IN_CAPTURE: frozenset({
        (1, "PL028", "hole_count"), (1, "PL028", "hole_diameter_mm"),
        (3, "PL002", "hole_count"), (5, "PL008", "hole_count"),
    }),
}


def _card():
    pages = selby_set.selby_pages()
    return evaluate(selby_set.SELBY_EXPECTATIONS, pages, selby_set.selby_matcher(),
                    selby_set.hole_resolver(pages))


def _keys(card, status):
    return {(o.expectation.page, o.expectation.mark, o.expectation.field)
            for o in card.of(status)}


def _flat_text(path) -> str:
    return " ".join((PdfReader(str(path)).pages[0].extract_text() or "").split())


# ======================================================================================
# 1. The scorecard runs — a TEST result, kept apart from the accuracy it reports.
# ======================================================================================
class TestTheScorecardRuns:
    def test_it_evaluates_every_expectation_exactly_once(self):
        card = _card()
        assert card.checked == len(selby_set.SELBY_EXPECTATIONS)

    def test_every_outcome_carries_one_of_the_four_statuses(self):
        card = _card()
        assert {o.status for o in card.outcomes} <= set(STATUSES)
        assert sum(card.counts.values()) == card.checked

    def test_the_report_is_repeatable(self):
        assert _card().counts == _card().counts


# ======================================================================================
# 2. The regression guard — a source-backed value cannot silently flip.
# ======================================================================================
class TestNoPinnedValueRegresses:
    @pytest.mark.parametrize("status", STATUSES)
    def test_the_pinned_set_for_each_status_is_unchanged(self, status):
        card = _card()
        assert _keys(card, status) == PINNED[status], (
            f"the {status} set changed — a source-backed value moved between outcomes")

    def test_a_previously_agreeing_member_value_still_agrees(self):
        """A concrete anchor, so the guard is legible if the parametrised one ever trips."""
        card = _card()
        assert card.status_of(5, "PL008", FIELD_LENGTH_MM) == AGREES
        assert card.status_of(1, "001", FIELD_LENGTH_MM) == AGREES
        assert card.status_of(32, "032", FIELD_LENGTH_MM) == AGREES


# ======================================================================================
# 3. Ambiguity is NEVER scored as a pass.
# ======================================================================================
class TestAmbiguityIsNeverAPass:
    def test_the_pl028_hole_datum_is_unresolved_and_never_agrees(self):
        card = _card()
        assert card.status_of(1, "PL028", FIELD_HOLE_PATTERN) == UNRESOLVED

    def test_the_unauthorised_carrier_identity_is_unresolved(self):
        card = _card()
        assert card.status_of(5, "005", FIELD_SECTION_IDENTITY) == UNRESOLVED
        assert card.status_of(8, "008", FIELD_SECTION_IDENTITY) == UNRESOLVED

    def test_the_conflicting_carrier_length_is_unresolved(self):
        card = _card()
        assert card.status_of(8, "008", FIELD_LENGTH_MM) == UNRESOLVED

    def test_the_hole_COUNT_is_never_scored_as_a_pass_or_a_defect(self):
        """A hole call-out carries a BOLT-GROUP quantity, not a hole count (PL002 records 2 while
        its drawing shows 4) — so every hole-count expectation stays NOT_IN_CAPTURE, and PL002's
        count never appears as an AGREES (2) or a DISAGREES (4 vs 2)."""
        card = _card()
        for key in ((1, "PL028", FIELD_HOLE_COUNT), (3, "PL002", FIELD_HOLE_COUNT),
                    (5, "PL008", FIELD_HOLE_COUNT)):
            assert card.status_of(*key) == NOT_IN_CAPTURE

    def test_the_captured_hole_diameter_agrees_and_a_bare_number_does_not(self):
        card = _card()
        # PL008's call-outs explicitly say '22mm holes' -> the drawing's 22 is AGREES
        assert card.status_of(5, "PL008", FIELD_HOLE_DIAMETER_MM) == AGREES
        # PL002's call-out is a bare '18' with no hole marker -> the diameter is not established
        assert card.status_of(3, "PL002", FIELD_HOLE_DIAMETER_MM) == UNRESOLVED


# ======================================================================================
# 4b. The hole evidence itself — captured, ambiguous and conflicting kept apart.
# ======================================================================================
class TestHoleEvidenceIsReadHonestly:
    def _evidence(self, mark):
        return hole_evidence_for(selby_set.selby_pages(), mark)

    def test_pl008s_explicit_call_outs_establish_22(self):
        evidence = self._evidence("PL008")
        assert evidence.status == STATUS_CAPTURED
        assert evidence.diameter_mm == 22.0
        assert all(c.source_page is not None for c in evidence.callouts)     # provenance kept
        assert any(c.verbatim == "22mm holes" for c in evidence.callouts)    # verbatim kept

    def test_a_nominal_bolt_is_never_read_as_a_hole_diameter(self):
        evidence = self._evidence("PL008")
        nominal = [c for c in evidence.callouts if c.kind == "NOMINAL_BOLT"]
        assert nominal and all(c.diameter_mm is None for c in nominal)

    def test_a_bare_number_claims_no_diameter(self):
        evidence = self._evidence("PL002")
        assert evidence.status == STATUS_AMBIGUOUS
        assert evidence.diameter_mm is None
        assert [c.verbatim for c in evidence.callouts] == ["18"]

    def test_a_member_with_no_call_out_is_missing_not_guessed(self):
        evidence = self._evidence("PL028")
        assert evidence.status == STATUS_MISSING and evidence.callouts == ()

    def test_scorecard_integrity_one_plates_evidence_cannot_agree_for_another(self):
        """A call-out on PL009's connection must not create an AGREES for PL008."""
        page = {"page_number": 5, "raw_members": [
                    {"mark": "008", "member_type": "beam", "section": "310UB40"},
                    {"mark": "PL009", "member_type": "plate", "section": "210x10PL"}],
                "raw_connections": [{"detail_reference": "VIEW A-A",
                                     "connects_members": ["008", "PL009"],
                                     "bolts": [{"quantity": 4, "size": "18mm holes"}]}]}
        resolve = selby_set.hole_resolver([page])
        foreign = resolve(SourceExpectation(page=5, mark="PL008", field=FIELD_HOLE_DIAMETER_MM,
                                            expected=18.0, source="synthetic"))
        own = resolve(SourceExpectation(page=5, mark="PL009", field=FIELD_HOLE_DIAMETER_MM,
                                        expected=18.0, source="synthetic"))
        assert foreign.status == NOT_IN_CAPTURE       # PL008 has no evidence here
        assert own.status == AGREES                   # PL009's own call-out agrees

    def test_the_gap_and_ambiguity_statuses_stay_distinct(self):
        card = _card()
        assert card.status_of(1, "PL028", FIELD_HOLE_DIAMETER_MM) == NOT_IN_CAPTURE   # no call-out
        assert card.status_of(3, "PL002", FIELD_HOLE_DIAMETER_MM) == UNRESOLVED      # evidence, no diameter
        assert NOT_IN_CAPTURE != UNRESOLVED

    def test_pl008_diameter_agreement_establishes_neither_count_nor_location(self):
        card = _card()
        assert card.status_of(5, "PL008", FIELD_HOLE_DIAMETER_MM) == AGREES
        assert card.status_of(5, "PL008", FIELD_HOLE_COUNT) == NOT_IN_CAPTURE
        assert not any(f in o.expectation.field
                       for o in card.outcomes
                       for f in ("position", "coordinate", "spacing", "symmetry"))

    def test_pl002s_drawing_expectation_does_not_authorise_capture_evidence(self):
        card = _card()
        assert card.status_of(3, "PL002", FIELD_HOLE_COUNT) == NOT_IN_CAPTURE       # never 2, never 4
        assert card.status_of(3, "PL002", FIELD_HOLE_DIAMETER_MM) == UNRESOLVED     # the bare '18'
        quantities = [c.recorded_quantity
                      for c in hole_evidence_for(selby_set.selby_pages(), "PL002").callouts]
        assert quantities == [2]     # the group quantity is preserved AS a group quantity

    def test_no_coordinate_is_ever_produced(self):
        fields = {f.name for f in dataclasses.fields(hole_callouts.HoleCallout)}
        assert fields == {"verbatim", "kind", "diameter_mm", "recorded_quantity",
                          "source_page", "source_detail", "source_members"}
        assert {"x", "y", "spacing", "pattern", "coordinates"} & fields == set()


# ======================================================================================
# 4. Known extraction discrepancies ARE identified.
# ======================================================================================
class TestKnownDiscrepanciesAreIdentified:
    def test_the_stray_sheet_suffix_is_reported_as_a_disagreement(self):
        card = _card()
        assert card.status_of(13, "", FIELD_DRAWING_NUMBER) == DISAGREES
        assert card.status_of(15, "", FIELD_DRAWING_NUMBER) == DISAGREES

    def test_no_other_value_disagrees(self):
        """The two sheet-label defects are the ONLY disagreements today — a third one is news."""
        assert len(_card().of(DISAGREES)) == 2


# ======================================================================================
# 5. The generated PDF is part of the review — its ACTUAL contents are checked.
# ======================================================================================
class TestTheGeneratedPdfIsChecked:
    def test_the_pl008_component_sheet_carries_the_source_geometry(self, tmp_path):
        solid = build_end_plate_with_holes(
            {"width": 340.0, "height": 180.0, "thickness": 20.0},
            {"diameter": 22.0, "quantity": 4, "horizontal_spacing": 170.0,
             "vertical_spacing": 90.0}, "PL008")
        out = generate_component_plate_detail_pdf(
            solid, tmp_path / "PL008.pdf", mark="PL008", section="180X20FL", length_mm=340.0,
            quantity=1, material="300", revision="A", date=datetime.date(2018, 10, 10))
        text = _flat_text(out)
        assert "PLATE: 340 × 180 × 20 mm" in text        # the drawing's own plate
        assert "HOLES: 4 × Ø22" in text                  # sheet 005 A-A: '4 x 22'
        assert "PATTERN: 170 H × 90 V" in text           # '85 | 170 | 85' / '45 | 90 | 45'

    def test_the_pl028_plate_sheet_is_incomplete_not_guessed(self, tmp_path):
        detail = PlateHoleDetail(
            quantity=2, diameter_mm=18.0, chain_along_length_mm=(30.0, 125.0),
            chain_along_width_mm=(55.0, 140.0, 55.0), source_drawing="Selby Square C1136",
            source_page=1, source_note="Selby Square C1136 sheet 001, PL028 plate detail",
            datum_origin=None, competing_dimensions_mm=(30.0, 35.0))
        placement = resolve_hole_placement(detail, plate_along_length_mm=155.0,
                                           plate_along_width_mm=250.0)
        assert placement.resolved is False and placement.centres == ()
        out = generate_component_plate_detail_pdf(
            cq.Solid.makeBox(250.0, 155.0, 12.0), tmp_path / "PL028.pdf", mark="PL028",
            section="250X12FL", length_mm=155.0, quantity=1, material="300", revision="A",
            date=datetime.date(2018, 10, 10), incomplete_notes=placement.reasons,
            incomplete_source=detail.source_note)
        text = _flat_text(out)
        assert "PLATE: 250 × 155 × 12 mm" in text        # the plate IS drawn
        assert "PLATE — HOLES NOT DRAWN" in text
        assert "INCOMPLETE" in text and "which end" in text
        assert "HOLES:" not in text                      # the holes are NOT drawn
