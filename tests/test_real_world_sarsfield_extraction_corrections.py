"""SARSFIELD EXTRACTION-QUALITY CORRECTIONS — the three defects, pinned against the page images.

WHAT THIS PINS
==============
A read-only audit of the five `tests/data/sarsfield_*_page_extractions.json` captures against their
page images found three extraction-quality defects. They are CORRECTED-OR-QUARANTINED through the
repository's EXISTING evidence-quality contract — `app/accuracy/scorecard.py`'s
AGREES / DISAGREES / UNRESOLVED / NOT_IN_CAPTURE — never by rewriting a capture:

  1. Detail 30/S102's captured content is the sheet's Detail 36 → DISAGREES (quarantined).
  2. PL032's captured `assembly_reference="1"` is not on the page → UNRESOLVED (unverified).
  3. Mark 041's printed `2 x 24` bolt group is absent from the capture → NOT_IN_CAPTURE (a gap).

EVERY TEST KEEPS FOUR DISTINCTIONS THE CORRECTION DEPENDS ON:

  * RAW model extraction  vs  IMAGE-VERIFIED evidence  — the capture on disk is untouched; the
    expectation's `source` is a page image, and the scorecard's `actual` is the raw recorded value.
  * CONFIRMED source fact  vs  UNVERIFIED field         — PL032's section/length/quantity are
    confirmed on both sheets; its assembly reference is not fixed by sheet 046. The 2026-10-18
    image + text-layer re-review found the earlier reference had copied the capture's
    `81x10PL`/qty 1 and `82x10FL`; the drawing values are `82X10PL` qty 3 and `82X10PL` qty 2, so
    those three rows are DISAGREES against the capture and are never counted as MATCHES.
  * A MISSING/INCORRECT detail association  vs  VERIFIED connection geometry — 30/S102's content is
    DISAGREES while 38/S101's is AGREES, and 041's captured plate relationships are intact.
  * A SOURCE-STATED assembly  vs  an EXTRACTION-GENERATED value — FABS 054x's allocation table
    states A006; sheet 046's `"1"` is the extraction's own value.

Nothing is written: no capture, no production data, no migration, no credential. The explicit-only
assembly-membership resolver is used exactly as it is and is never modified.

THE S401 SWEEP (added after the correction milestone)
=====================================================
A bounded, read-only sweep of structural sheet S401 rev E checks every detail reference whose
printed fastener sizes and plate thickness the page image fixes. It confirms the reported 29/S102
and 33/S102 fastener defects and finds further mismatches on the same sheet (20, 22, 25, 28, 30),
records the gaps (24, 29, 32, 36, 37) as NOT_IN_CAPTURE rather than agreement, and verifies the
details the capture got right (21, 23, 26, 31, 32, 34, 35, 36, 38). Every expectation names the
sheet image and its own detail reference.
"""
from __future__ import annotations

import json
import os
from pathlib import Path

os.environ.setdefault("SUPABASE_URL", "https://sarsfield-corrections.test.supabase.co")
os.environ.setdefault("SUPABASE_SERVICE_ROLE_KEY", "sarsfield-corrections-placeholder-not-a-credential")

import pytest  # noqa: E402

from app.accuracy.scorecard import (  # noqa: E402
    AGREES,
    DISAGREES,
    NOT_IN_CAPTURE,
    STATUSES,
    UNRESOLVED,
)
from app.accuracy.sarsfield_set import (  # noqa: E402
    CAPTURE_FILES,
    FABRICATION_ISSUE_REVISION,
    FIELD_ASSEMBLY_REFERENCE,
    FIELD_BOLT_GROUP,
    FIELD_DETAIL_BOLT_GRADE,
    FIELD_DETAIL_BOLT_SIZES,
    FIELD_DETAIL_CONTENT,
    FIELD_DETAIL_PLATE_THICKNESS,
    STRUCTURAL_TO_FABRICATION_LINKAGE,
    SARSFIELD_EXPECTATIONS,
    sarsfield_documents,
    sarsfield_scorecards,
)

REPO = Path(__file__).resolve().parents[1]
CAPTURE_DIR = REPO / "tests" / "data"

MARK_041 = "041"
MARK_043 = "043"
MARK_PL032 = "PL032"
ASSEMBLY_A006 = "A006"


def _cards():
    return sarsfield_scorecards()


def _card(document: str):
    return _cards()[document]


def _raw(document: str, page_number: int) -> dict:
    return next(p for p in sarsfield_documents()[document] if p["page_number"] == page_number)


# ======================================================================================
# 1. The raw model output is preserved — quarantine is a STATUS, never an edit.
# ======================================================================================
class TestRawModelOutputIsPreserved:
    def test_the_capture_bytes_are_identical_before_and_after_scoring(self):
        before = {name: (CAPTURE_DIR / name).read_bytes() for name in CAPTURE_FILES.values()}
        _cards()
        after = {name: (CAPTURE_DIR / name).read_bytes() for name in CAPTURE_FILES.values()}
        assert before == after

    def test_the_defective_raw_values_are_still_on_disk_verbatim(self):
        """Every value the correction QUARANTINES is exactly as the model recorded it."""
        # Defect 2 — the unverified assembly reference survives untouched.
        pl032 = next(m for m in _raw("fabs", 38)["raw_members"] if m["mark"] == MARK_PL032)
        assert pl032["assembly_reference"] == "1"
        # Defect 1 — the mis-associated Detail 30 content survives untouched.
        call = next(c for c in _raw("structure", 12)["raw_connections"]
                    if c["detail_reference"] == "30/S102")
        assert call["connection_type"] == "bolted top plate connection"
        # Defect 3 — the recorded VIEW A-A carries no bolt entry at all.
        view_aa = next(c for c in _raw("fabs", 34)["raw_connections"]
                       if c["detail_reference"] == "VIEW A-A")
        assert not view_aa.get("bolts")

    def test_the_scorecard_reports_the_raw_value_as_the_actual(self):
        outcome = next(o for o in _card("structure").outcomes
                       if o.expectation.mark == "30/S102")
        assert outcome.actual == "bolted top plate connection"      # RAWS, not a corrected value
        assert outcome.expectation.source.startswith("Structural drawing S401 image")


# ======================================================================================
# 2. Defect 1 — Detail 30/S102's content is quarantined; a correct association is verified.
# ======================================================================================
class TestDetail30AssociationIsQuarantined:
    def test_the_captured_detail_30_content_disagrees_with_the_sheet(self):
        assert _card("structure").status_of(12, "30/S102", FIELD_DETAIL_CONTENT) == DISAGREES

    def test_the_outcome_names_the_mismatch_and_cites_the_image(self):
        outcome = next(o for o in _card("structure").outcomes if o.expectation.mark == "30/S102")
        assert "not the detail the sheet draws" in outcome.note
        assert "DETAIL 30" in outcome.expectation.source
        assert "page-12.png" in outcome.expectation.source

    def test_a_correct_detail_association_is_verified_at_the_same_time(self):
        """38/S101's captured content DOES match the sheet — the check is not simply 'everything
        disagrees', so the quarantine of 30/S102 is a finding about that record, not a blanket."""
        assert _card("structure").status_of(12, "38/S101", FIELD_DETAIL_CONTENT) == AGREES

    def test_041_and_043_plate_relationships_are_captured_geometry_not_the_bad_association(self):
        """The 041/043 plate relationships are image-verified and unaffected by the 30/S102 record."""
        fabs = _raw("fabs", 34)
        joined = sorted([c["connects_members"] for c in fabs["raw_connections"]
                         if MARK_041 in c["connects_members"]])
        assert joined == [sorted(["041", "PL006"]), sorted(["041", "PL031"])]
        assert _card("fabs").status_of(34, MARK_041, "section") == AGREES


# ======================================================================================
# 3. Defect 2 — PL032: the capture's section/quantity are wrong on BOTH sheets; the
#    assembly reference remains UNVERIFIED. (2026-10-18 image + text-layer re-review.)
# ======================================================================================
class TestPL032ReviewedAgainstTheImages:
    def test_sheet_046_prints_82X10PL_218_qty_3(self):
        """FABS 046 p38 prints `PL032 82X10PL 300+ 218 3`; the capture recorded 81x10PL qty 1."""
        card = _card("fabs")
        assert card.status_of(38, MARK_PL032, "section") == DISAGREES   # drawing 82X10PL
        assert card.status_of(38, MARK_PL032, "length_mm") == AGREES    # 218
        assert card.status_of(38, MARK_PL032, "quantity") == DISAGREES  # drawing 3

    def test_the_a006_schedule_prints_82X10PL_218_qty_2(self):
        """ASSY A006 p6 prints `PL032 82X10PL 300+ 218 2`; the capture recorded 82x10FL."""
        card = _card("assy")
        assert card.status_of(6, MARK_PL032, "section") == DISAGREES    # drawing 82X10PL
        assert card.status_of(6, MARK_PL032, "length_mm") == AGREES     # 218
        assert card.status_of(6, MARK_PL032, "quantity") == AGREES      # 2

    def test_the_raw_capture_defects_survive_untouched(self):
        """The scorecard reports the capture, not a corrected copy of it."""
        fabs_046 = next(m for m in _raw("fabs", 38)["raw_members"] if m["mark"] == MARK_PL032)
        assy = next(m for m in _raw("assy", 6)["raw_members"] if m["mark"] == MARK_PL032)
        assert (fabs_046["section"], fabs_046["quantity"]) == ("81x10PL", 1)
        assert (assy["section"], assy["quantity"]) == ("82x10FL", 2)

    def test_each_reviewed_row_records_its_image_and_text_layer_value(self):
        """Image review and text extraction are recorded side by side; neither is substituted."""
        fabs = {(e.page, e.field): e for e in SARSFIELD_EXPECTATIONS["fabs"]
                if e.mark == MARK_PL032}
        assy = {(e.page, e.field): e for e in SARSFIELD_EXPECTATIONS["assy"]
                if e.mark == MARK_PL032}
        for field in ("section", "length_mm", "quantity"):
            assert "page-38.png" in fabs[(38, field)].source
            assert "PDF text layer" in fabs[(38, field)].source
            assert "82X10PL" in fabs[(38, field)].source
            assert "page-6.png" in assy[(6, field)].source
            assert "PDF text layer" in assy[(6, field)].source
            assert "82X10PL" in assy[(6, field)].source

    def test_the_assembly_reference_field_is_not_scored_as_confirmed(self):
        assert _card("fabs").status_of(38, MARK_PL032, FIELD_ASSEMBLY_REFERENCE) == UNRESOLVED

    def test_the_unverified_field_is_not_turned_into_a_confirmed_source_conflict(self):
        outcome = next(o for o in _card("fabs").outcomes
                       if o.expectation.mark == MARK_PL032
                       and o.expectation.field == FIELD_ASSEMBLY_REFERENCE)
        assert outcome.status == UNRESOLVED and outcome.actual is None
        assert "does not fix this value" in outcome.note


# ======================================================================================
# 4. Defect 3 — Mark 041's bolt group is a GAP; 043's is captured, from ITS OWN image.
# ======================================================================================
class TestMark041BoltGroup:
    def test_041s_printed_bolt_group_is_missing_from_the_capture(self):
        assert _card("fabs").status_of(34, MARK_041, FIELD_BOLT_GROUP) == NOT_IN_CAPTURE

    def test_043s_own_bolt_group_is_verified_from_its_own_sheet(self):
        assert _card("fabs").status_of(36, MARK_043, FIELD_BOLT_GROUP) == AGREES

    def test_the_two_expectations_cite_two_different_page_images(self):
        """No value was copied from page 36 onto page 34: each expectation cites its own image."""
        by_key = {(e.page, e.mark): e for e in SARSFIELD_EXPECTATIONS["fabs"]
                  if e.field == FIELD_BOLT_GROUP}
        p34, p36 = by_key[(34, MARK_041)], by_key[(36, MARK_043)]
        assert "page-34.png" in p34.source and "page-36.png" not in p34.source
        assert "page-36.png" in p36.source and "page-34.png" not in p36.source


# ======================================================================================
# 5. Membership — 041/043 stay UNRESOLVED; a source-stated assembly is distinguished.
# ======================================================================================
class TestMembershipSafeguard:
    def test_neither_041_nor_043_has_a_source_stated_assembly(self):
        card = _card("fabs")
        assert card.status_of(34, MARK_041, FIELD_ASSEMBLY_REFERENCE) == UNRESOLVED
        assert card.status_of(36, MARK_043, FIELD_ASSEMBLY_REFERENCE) == UNRESOLVED

    def test_a_source_stated_assembly_is_verified_from_its_own_allocation_table(self):
        """PL032's A006 membership IS source-stated — on sheet 054x's allocation table, not inferred."""
        outcome = next(o for o in _card("fabs").outcomes
                       if o.expectation.page == 44 and o.expectation.mark == MARK_PL032
                       and o.expectation.field == FIELD_ASSEMBLY_REFERENCE)
        assert outcome.status == AGREES and outcome.actual == ASSEMBLY_A006
        assert "ALLOCATION TO MULTI-MEMBER ASSEMBLIES" in outcome.expectation.source

    def test_the_explicit_only_resolver_still_refuses_041_and_043(self):
        from app.cad_engine.assembly_membership import (
            ASSEMBLY_MEMBERSHIP_UNRESOLVED,
            MEMBERSHIP_NO_ASSEMBLY_REFERENCE,
            assembly_membership,
        )

        pages = sarsfield_documents()["fabs"]
        for mark in (MARK_041, MARK_043):
            result = assembly_membership(mark, ASSEMBLY_A006, pages)
            assert result.state == ASSEMBLY_MEMBERSHIP_UNRESOLVED
            assert result.reason == MEMBERSHIP_NO_ASSEMBLY_REFERENCE

    def test_the_resolver_behaviour_is_unchanged_for_the_uncorroborated_field(self):
        """The resolver still reports the CAPTURE's conflict (its behaviour is not weakened), while
        the scorecard separately records that the field driving it is UNVERIFIED."""
        from app.cad_engine.assembly_membership import (
            MEMBERSHIP_CONFLICTING_ASSEMBLY,
            assembly_membership,
        )

        result = assembly_membership(MARK_PL032, ASSEMBLY_A006, sarsfield_documents()["fabs"])
        assert result.reason == MEMBERSHIP_CONFLICTING_ASSEMBLY
        assert _card("fabs").status_of(38, MARK_PL032, FIELD_ASSEMBLY_REFERENCE) == UNRESOLVED


# ======================================================================================
# 6. The existing contract is reused unchanged — no parallel vocabulary, no new status.
# ======================================================================================
class TestTheContractIsReused:
    def test_no_new_reconciliation_status_was_created(self):
        assert STATUSES == (AGREES, DISAGREES, UNRESOLVED, NOT_IN_CAPTURE)

    def test_every_outcome_uses_the_existing_status_vocabulary(self):
        statuses = {o.status for card in _cards().values() for o in card.outcomes}
        assert statuses <= set(STATUSES)

    def test_the_three_defects_are_all_reported(self):
        cards = _cards()
        assert cards["structure"].of(DISAGREES)                          # 30/S102 content
        assert cards["fabs"].status_of(38, MARK_PL032, FIELD_ASSEMBLY_REFERENCE) == UNRESOLVED
        assert cards["fabs"].status_of(34, MARK_041, FIELD_BOLT_GROUP) == NOT_IN_CAPTURE

    def test_every_expectation_cites_a_page_image_or_a_sheet(self):
        for document, expectations in SARSFIELD_EXPECTATIONS.items():
            for expectation in expectations:
                assert expectation.source, (document, expectation.field)
                assert "image" in expectation.source or "material list" in expectation.source


# ======================================================================================
# 6b. The frozen 62-row baseline, and the revision-linkage record.
# ======================================================================================
class TestTheFrozenBaseline:
    def test_the_scorecard_checks_62_rows_and_counts_them_honestly(self):
        """The baseline is reproducible with no model call, and no conflicted row is a match."""
        cards = _cards()
        totals = {status: sum(card.counts[status] for card in cards.values())
                  for status in STATUSES}
        assert sum(totals.values()) == 62
        assert totals == {AGREES: 34, DISAGREES: 17, UNRESOLVED: 4, NOT_IN_CAPTURE: 7}
        # The three PL032 rows the earlier baseline masked as matches are DISAGREES.
        assert cards["fabs"].status_of(38, MARK_PL032, "section") == DISAGREES
        assert cards["fabs"].status_of(38, MARK_PL032, "quantity") == DISAGREES
        assert cards["assy"].status_of(6, MARK_PL032, "section") == DISAGREES

    def test_the_fabrication_issue_revision_is_verified(self):
        assert FABRICATION_ISSUE_REVISION == "VERIFIED"

    def test_the_structural_to_fabrication_linkage_stays_unverified(self):
        assert STRUCTURAL_TO_FABRICATION_LINKAGE == "UNVERIFIED"


# ======================================================================================
# 7. The S401 sweep — every detail reference whose printed values the page image fixes.
# ======================================================================================
S401 = "structure"


def _s401_outcome(detail_reference: str, field: str):
    return next(o for o in _card(S401).outcomes
                if o.expectation.mark == detail_reference and o.expectation.field == field)


class TestTheS401Sweep:
    def test_the_two_reported_discrepancies_are_confirmed_against_the_image(self):
        assert _card(S401).status_of(12, "29/S102", FIELD_DETAIL_BOLT_SIZES) == DISAGREES
        assert _card(S401).status_of(12, "33/S102", FIELD_DETAIL_BOLT_SIZES) == DISAGREES
        # 29 prints '2 - M12 BOLTS'; the capture recorded M16. 33 prints 'M12-800'; recorded M13.
        assert _s401_outcome("29/S102", FIELD_DETAIL_BOLT_SIZES).actual == "M16"
        assert _s401_outcome("33/S102", FIELD_DETAIL_BOLT_SIZES).actual == "M13"

    def test_the_reported_details_also_agree_where_the_sheet_is_right(self):
        """33's plate is correct, so the sweep reports BOTH: not a blanket 'the record is wrong'."""
        assert _card(S401).status_of(12, "33/S102", FIELD_DETAIL_PLATE_THICKNESS) == AGREES
        assert _s401_outcome("33/S102", FIELD_DETAIL_PLATE_THICKNESS).actual == "45"

    def test_additional_fastener_mismatches_found_on_the_same_sheet(self):
        card = _card(S401)
        assert card.status_of(12, "20/S101", FIELD_DETAIL_BOLT_SIZES) == DISAGREES  # sheet: no bolts
        assert card.status_of(12, "22/S101", FIELD_DETAIL_BOLT_SIZES) == DISAGREES  # sheet: 3-8G screws
        assert card.status_of(12, "25/S101", FIELD_DETAIL_BOLT_SIZES) == DISAGREES  # extra 2 x M12
        assert card.status_of(12, "30/S102", FIELD_DETAIL_BOLT_SIZES) == DISAGREES  # sheet: no bolts

    def test_an_additional_plate_thickness_mismatch(self):
        assert _card(S401).status_of(12, "28/S101", FIELD_DETAIL_PLATE_THICKNESS) == DISAGREES
        assert _s401_outcome("28/S101", FIELD_DETAIL_PLATE_THICKNESS).actual == "13"  # sheet: 10mm

    def test_fastener_gaps_are_not_read_as_agreement(self):
        card = _card(S401)
        assert card.status_of(12, "24/S101", FIELD_DETAIL_BOLT_SIZES) == NOT_IN_CAPTURE
        assert card.status_of(12, "37/S102", FIELD_DETAIL_BOLT_SIZES) == NOT_IN_CAPTURE
        assert card.status_of(12, "29/S102", FIELD_DETAIL_PLATE_THICKNESS) == NOT_IN_CAPTURE
        assert card.status_of(12, "36/S102", FIELD_DETAIL_PLATE_THICKNESS) == NOT_IN_CAPTURE

    def test_the_details_the_capture_got_right_are_verified(self):
        card = _card(S401)
        for ref in ("21/S101", "23/S101", "26/S101", "31/S102", "32/S102", "34/S102", "35/S102",
                    "36/S102"):
            assert card.status_of(12, ref, FIELD_DETAIL_BOLT_SIZES) == AGREES, ref
        for ref in ("21/S101", "22/S101", "23/S101", "25/S101", "26/S101", "34/S102", "38/S101"):
            assert card.status_of(12, ref, FIELD_DETAIL_PLATE_THICKNESS) == AGREES, ref

    def test_a_printed_grade_is_compared_and_an_unprinted_grade_is_unresolved(self):
        """Source-stated vs extraction-generated: 36 prints '4.6/S' (the capture says 8.8 →
        DISAGREES); 31 prints only 'M12 BOLTS', so its grade is not fixed by the sheet → UNRESOLVED."""
        card = _card(S401)
        assert card.status_of(12, "36/S102", FIELD_DETAIL_BOLT_GRADE) == DISAGREES
        assert _s401_outcome("36/S102", FIELD_DETAIL_BOLT_GRADE).actual == "8.8"
        assert card.status_of(12, "31/S102", FIELD_DETAIL_BOLT_GRADE) == UNRESOLVED
        assert _s401_outcome("31/S102", FIELD_DETAIL_BOLT_GRADE).actual is None

    def test_every_sweep_expectation_cites_its_own_detail_reference_and_image(self):
        sweep_fields = (FIELD_DETAIL_BOLT_SIZES, FIELD_DETAIL_PLATE_THICKNESS,
                        FIELD_DETAIL_BOLT_GRADE)
        for expectation in SARSFIELD_EXPECTATIONS[S401]:
            if expectation.field not in sweep_fields:
                continue
            assert expectation.page == 12
            assert expectation.source.startswith("Structural drawing S401 image")
            assert expectation.mark in expectation.source, expectation.mark
            # The cited detail reference is the one this expectation is keyed by — no neighbour's.
            assert expectation.source.count("DETAIL") == 1

    def test_the_sweep_is_bounded_to_the_one_reference_detail(self):
        """Every swept detail carries an explicit S101/S102 sheet reference; nothing is invented."""
        for expectation in SARSFIELD_EXPECTATIONS[S401]:
            if expectation.field in (FIELD_DETAIL_BOLT_SIZES, FIELD_DETAIL_PLATE_THICKNESS,
                                     FIELD_DETAIL_BOLT_GRADE):
                assert expectation.mark.endswith(("/S101", "/S102"))


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(pytest.main([__file__, "-q"]))
