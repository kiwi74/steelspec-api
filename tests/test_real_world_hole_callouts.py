"""J63I1 — THE PLATE HOLE CALL-OUT: what the extraction already holds, read honestly.

WHAT THIS PROVES
================
`app.validation.hole_callouts` reads the hole evidence the extraction ALREADY recorded — the
`bolts[].size` strings on a connection — and separates three things a bare string can be: an
explicit hole call-out (a diameter), a nominal bolt (never a diameter), and an unlabelled number
(no diameter). It then reports, per member, whether that evidence is CAPTURED, MISSING, AMBIGUOUS
or CONFLICTING.

WHAT IT DOES NOT DO, AND WHAT IS ASSERTED HERE
==============================================
  * NO COUNT is read from a call-out: the drawing's BOLT-GROUP quantity is preserved AS a bolt
    quantity (sheet 003's PL002 records 2 while its drawing shows 4) and is never a hole count.
  * NO CONFLICT is manufactured: a connection naming two plates says nothing about which plate its
    holes belong to, so its call-out is attributed to neither.
  * NO COORDINATE, SPACING OR PATTERN is ever produced — asserted structurally.

OFFLINE: this file calls no model and touches no network, and a static check below keeps it that
way — `hole_callouts` must import neither the vision client nor a database.
"""
from __future__ import annotations

import dataclasses
import inspect
import os
from pathlib import Path

os.environ.setdefault("SUPABASE_URL", "https://hole-callouts.test.supabase.co")
os.environ.setdefault("SUPABASE_SERVICE_ROLE_KEY", "hole-callouts-placeholder-not-a-credential")

import pytest  # noqa: E402

from app.validation import hole_callouts  # noqa: E402
from app.validation.hole_callouts import (  # noqa: E402
    KIND_AMBIGUOUS,
    KIND_HOLE_DIAMETER,
    KIND_NOMINAL_BOLT,
    STATUS_AMBIGUOUS,
    STATUS_CAPTURED,
    STATUS_CONFLICTING,
    STATUS_MISSING,
    HoleCallout,
    HoleEvidence,
    hole_evidence_for,
    read_hole_callout,
)


def _callout(size, quantity=4):
    return read_hole_callout(size, quantity, source_page=5, source_detail="VIEW A-A",
                             source_members=("PL008",))


# ======================================================================================
# 1. Reading one string for what it is.
# ======================================================================================
class TestReadingOneCallout:
    @pytest.mark.parametrize("size,diameter", [
        ("22mm holes", 22.0), ("18mm holes", 18.0), ("22mm diameter", 22.0),
        ("18mm diameter holes", 18.0), ("18mm dia holes", 18.0), ("Ø18mm holes", 18.0),
    ])
    def test_an_explicit_hole_call_out_states_a_diameter(self, size, diameter):
        callout = _callout(size)
        assert callout.kind == KIND_HOLE_DIAMETER and callout.diameter_mm == diameter

    def test_a_nominal_bolt_is_never_a_hole_diameter(self):
        callout = _callout("M22")
        assert callout.kind == KIND_NOMINAL_BOLT and callout.diameter_mm is None

    @pytest.mark.parametrize("size", [
        "4 x 22mm holes",           # a COUNT and a diameter
        "2 No. 18mm dia holes",     # a count spelled 'No.' and a diameter
        "6mm FW to 18mm holes",     # a WELD size and a diameter
        "M20 22mm holes",           # a bolt designation and a diameter
    ])
    def test_two_numbers_in_one_string_claim_no_diameter(self, size):
        """Which number is the diameter cannot be told from the string, so a count or a weld size
        is NEVER silently read as one — the registry of the bug this rule closes."""
        callout = _callout(size)
        assert callout.kind == KIND_AMBIGUOUS and callout.diameter_mm is None

    @pytest.mark.parametrize("size", ["22", "18", "22mm", "  ", "holes"])
    def test_a_bare_or_unlabelled_string_claims_no_diameter(self, size):
        callout = read_hole_callout(size, 4, source_page=5)
        if size.strip():
            assert callout.kind == KIND_AMBIGUOUS and callout.diameter_mm is None
        else:
            assert callout is None                       # nothing recorded -> nothing read

    def test_an_empty_or_missing_size_is_no_call_out(self):
        assert read_hole_callout(None, 4, source_page=5) is None
        assert read_hole_callout("", 4, source_page=5) is None

    def test_the_verbatim_string_and_provenance_are_kept(self):
        callout = _callout("22mm holes")
        assert callout.verbatim == "22mm holes"
        assert (callout.source_page, callout.source_detail, callout.source_members) == \
               (5, "VIEW A-A", ("PL008",))

    def test_the_recorded_quantity_is_a_group_quantity_never_a_hole_count(self):
        assert _callout("18mm holes", quantity=2).recorded_quantity == 2
        assert _callout("18mm holes", quantity=None).recorded_quantity is None

    def test_a_non_hole_kind_may_not_carry_a_diameter(self):
        with pytest.raises(ValueError):
            HoleCallout(verbatim="M22", kind=KIND_NOMINAL_BOLT, diameter_mm=22.0,
                        recorded_quantity=2, source_page=5, source_detail=None,
                        source_members=())

    def test_the_record_carries_no_position_or_pattern_field(self):
        names = {f.name for f in dataclasses.fields(HoleCallout)}
        assert {"x", "y", "spacing", "pattern", "coordinates", "offset"} & names == set()


# ======================================================================================
# 2. Aggregating a member's evidence — captured, missing, ambiguous, conflicting.
# ======================================================================================
def _page(number, members, connection):
    return {"page_number": number, "raw_members": members, "raw_connections": [connection]}


def _connection(sizes, members, detail="VIEW A-A"):
    return {"detail_reference": detail, "connects_members": members,
            "bolts": [{"quantity": 4, "size": s} for s in sizes]}


_PLATE = {"mark": "PL008", "member_type": "plate", "section": "180x20FL"}
_BEAM = {"mark": "008", "member_type": "beam", "section": "310UB40"}


class TestAggregatingEvidence:
    def test_one_diameter_is_captured(self):
        pages = [_page(5, [_BEAM, _PLATE], _connection(["22mm holes"], ["008", "PL008"]))]
        evidence = hole_evidence_for(pages, "PL008")
        assert evidence.status == STATUS_CAPTURED and evidence.diameter_mm == 22.0

    def test_no_call_out_at_all_is_missing(self):
        pages = [_page(5, [_BEAM, _PLATE],
                       {"detail_reference": None, "connects_members": ["008", "PL008"]})]
        assert hole_evidence_for(pages, "PL008").status == STATUS_MISSING

    def test_a_nominal_bolt_alone_is_ambiguous_not_a_diameter(self):
        pages = [_page(5, [_BEAM, _PLATE], _connection(["M22"], ["008", "PL008"]))]
        assert hole_evidence_for(pages, "PL008").status == STATUS_AMBIGUOUS

    def test_call_outs_that_state_no_diameter_are_ambiguous(self):
        pages = [_page(5, [_BEAM, _PLATE], _connection(["22"], ["008", "PL008"]))]
        assert hole_evidence_for(pages, "PL008").status == STATUS_AMBIGUOUS

    def test_two_different_diameters_are_conflicting_never_a_choice(self):
        pages = [_page(5, [_BEAM, _PLATE], _connection(["22mm holes"], ["008", "PL008"])),
                 _page(28, [_PLATE], _connection(["18mm holes"], ["PL008"]))]
        evidence = hole_evidence_for(pages, "PL008")
        assert evidence.status == STATUS_CONFLICTING
        assert evidence.diameters == frozenset({18.0, 22.0})
        assert evidence.diameter_mm is None                 # no diameter is chosen

    def test_a_two_plate_connection_attributes_to_neither(self):
        other = {"mark": "PL009", "member_type": "plate", "section": "210x10PL"}
        pages = [_page(28, [_PLATE, other], _connection(["18mm holes"], ["PL008", "PL009"]))]
        assert hole_evidence_for(pages, "PL008").status == STATUS_MISSING
        assert hole_evidence_for(pages, "PL009").status == STATUS_MISSING

    def test_a_call_out_is_never_attributed_to_the_beam(self):
        pages = [_page(5, [_BEAM, _PLATE], _connection(["22mm holes"], ["008", "PL008"]))]
        assert hole_evidence_for(pages, "008").status == STATUS_MISSING


# ======================================================================================
# 3. The real fixtures — and the offline guarantee.
# ======================================================================================
class TestTheRealFixtures:
    def _evidence(self, mark):
        return hole_evidence_for(selby_set_pages(), mark)

    def test_pl008s_explicit_call_outs_establish_22(self):
        assert self._evidence("PL008").diameter_mm == 22.0

    def test_pl002s_bare_number_establishes_nothing(self):
        assert self._evidence("PL002").status == STATUS_AMBIGUOUS

    def test_pl028_has_no_call_out_at_all(self):
        assert self._evidence("PL028").status == STATUS_MISSING

    def test_a_lesson_from_the_sheets_is_preserved(self):
        """PL002's recorded group quantity is 2 while its drawing shows 4 holes — the quantity is
        kept as a group quantity and is NOT a hole count."""
        quantities = [c.recorded_quantity for c in self._evidence("PL002").callouts]
        assert quantities == [2]


def selby_set_pages():
    from app.accuracy import selby_set
    return selby_set.selby_pages()


class TestItStaysOffline:
    def test_the_module_imports_no_model_and_no_database(self):
        source = inspect.getsource(hole_callouts)
        for forbidden in ("anthropic", "supabase", "requests", "httpx", "urllib"):
            assert forbidden not in source.lower(), forbidden


# ======================================================================================
# 4. Attribution correctness — a call-out reaches a plate ONLY where the evidence does.
# ======================================================================================
_OTHER_PLATE = {"mark": "PL009", "member_type": "plate", "section": "210x10PL"}


class TestAttributionCorrectness:
    def test_a_call_out_on_a_neighbouring_connection_is_not_attributed(self):
        """PL009's call-out sits on PL008's page; that is not evidence about PL008."""
        pages = [_page(5, [_BEAM, _OTHER_PLATE], _connection(["18mm holes"], ["008", "PL009"]))]
        assert hole_evidence_for(pages, "PL008").status == STATUS_MISSING
        assert hole_evidence_for(pages, "PL009").status == STATUS_CAPTURED

    def test_a_general_note_is_not_plate_hole_evidence(self):
        """A hole-like statement anywhere but a connection's own bolt entry is NOT evidence."""
        page = {"page_number": 5, "raw_members": [_BEAM, _PLATE], "raw_connections": [],
                "notes": ["ALL WELDS 6 mm FWAR UNO", "4 x 22 holes"],
                "general_notes": ["22mm holes"], "drawing_title": "22mm holes"}
        assert hole_evidence_for([page], "PL008").status == STATUS_MISSING

    def test_a_call_out_on_a_beam_connection_is_never_a_plate_diameter(self):
        pages = [_page(5, [_BEAM], _connection(["22mm holes"], ["008"]))]
        assert hole_evidence_for(pages, "008").status == STATUS_MISSING

    def test_duplicate_call_outs_do_not_inflate_evidence(self):
        one = [_page(5, [_BEAM, _PLATE], _connection(["22mm holes"], ["008", "PL008"]))]
        many = [_page(n, [_BEAM, _PLATE], _connection(["22mm holes"], ["008", "PL008"]))
                for n in range(5, 25)]
        a, b = hole_evidence_for(one, "PL008"), hole_evidence_for(many, "PL008")
        assert a.status == b.status == STATUS_CAPTURED
        assert a.diameters == b.diameters == frozenset({22.0})    # 20 copies are still ONE diameter

    def test_provenance_is_retained_on_every_call_out(self):
        pages = [_page(5, [_BEAM, _PLATE],
                       _connection(["22mm holes"], ["008", "PL008"], detail="VIEW A-A"))]
        callout = hole_evidence_for(pages, "PL008").callouts[0]
        assert (callout.verbatim, callout.source_page, callout.source_detail,
                callout.source_members) == ("22mm holes", 5, "VIEW A-A", ("PL008",))

    def test_conflicting_diameters_stay_unresolved(self):
        pages = [_page(5, [_BEAM, _PLATE], _connection(["22mm holes"], ["008", "PL008"])),
                 _page(9, [_PLATE], _connection(["18mm holes"], ["PL008"]))]
        evidence = hole_evidence_for(pages, "PL008")
        assert evidence.status == STATUS_CONFLICTING and evidence.diameter_mm is None


# ======================================================================================
# 5. The record's own invariants — a contradictory aggregate is refused.
# ======================================================================================
class TestTheEvidenceInvariants:
    @pytest.mark.parametrize("status,diameters,callouts", [
        (STATUS_CAPTURED, frozenset(), ()),                      # nothing captured
        (STATUS_CAPTURED, frozenset({22.0, 18.0}), ()),          # two diameters is not "captured"
        (STATUS_CONFLICTING, frozenset({22.0}), ()),             # one diameter is not a conflict
        (STATUS_AMBIGUOUS, frozenset(), ()),                     # no call-out cannot be ambiguous
        (STATUS_MISSING, frozenset(), ("a call-out",)),          # "missing" with evidence present
    ])
    def test_a_self_contradictory_record_is_refused(self, status, diameters, callouts):
        with pytest.raises(ValueError):
            HoleEvidence(mark="PL008", callouts=callouts, diameters=diameters, status=status)

    def test_the_three_absence_statuses_stay_distinct(self):
        missing = hole_evidence_for(
            [_page(5, [_BEAM, _PLATE],
                   {"detail_reference": None, "connects_members": ["008", "PL008"]})], "PL008")
        ambiguous = hole_evidence_for(
            [_page(5, [_BEAM, _PLATE], _connection(["22"], ["008", "PL008"]))], "PL008")
        conflicting = hole_evidence_for(
            [_page(5, [_BEAM, _PLATE], _connection(["22mm holes"], ["008", "PL008"])),
             _page(9, [_PLATE], _connection(["18mm holes"], ["PL008"]))], "PL008")
        assert {missing.status, ambiguous.status, conflicting.status} == \
               {STATUS_MISSING, STATUS_AMBIGUOUS, STATUS_CONFLICTING}
        for evidence in (missing, ambiguous, conflicting):
            assert evidence.diameter_mm is None
