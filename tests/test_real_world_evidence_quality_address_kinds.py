"""STAGE 4B — EXPLICIT EVIDENCE ADDRESS KINDS, AND FAIL-CLOSED LOOKUPS.

WHAT THIS PROVES
================
A connection's `detail_reference` and a member's `mark` are both plain strings, and both live in
`SourceExpectation.mark`. Before this stage a lookup matched on the address ALONE, so a MEMBER's
expectation answered a CONNECTION's question whenever the two spelled the same string — the
`041` collision Stage 4A found. Every assessed field now DECLARES the kind of address it is stated
at, and a lookup that does not hold that kind of address fails closed:

  * a member expectation for mark `041` cannot qualify a connection whose detail reference is `041`;
  * a connection-detail expectation cannot qualify a member-mark lookup;
  * correctly typed, fully matched expectations still resolve to their intended statuses;
  * a missing, unknown or mismatched kind is `NOT_EVALUATED`;
  * the Stage 0 project-scope boundary is untouched;
  * the card note states a cause only when the data establishes one.

WHAT THIS DOES NOT PROVE
========================
Nothing about engineering correctness, and NOT that A006 membership is established for marks 041
or 043 — they remain UNRESOLVED for A006. No source expectation, capture or registry entry changes.

READ-ONLY: no capture, source PDF, production data, credential, permission or migration is touched.
"""
from __future__ import annotations

import os
from types import SimpleNamespace

os.environ.setdefault("SUPABASE_URL", "https://evidence-address-kinds.test.supabase.co")
os.environ.setdefault("SUPABASE_SERVICE_ROLE_KEY", "evidence-address-kinds-placeholder")

import pytest  # noqa: E402

from app.accuracy.sarsfield_set import sarsfield_documents  # noqa: E402
from app.report import pdf_generator  # noqa: E402
from app.validation import evidence_quality as eq  # noqa: E402
from app.validation.evidence_quality_context import quality_for_reconstruction  # noqa: E402

PROJECT = "P-SARSFIELD"


def _qualities(document, drawing_id):
    return quality_for_reconstruction(
        SimpleNamespace(drawing_id=drawing_id, project_id=PROJECT,
                        accumulated=SimpleNamespace(pages=sarsfield_documents()[document])),
        project_id=PROJECT,
    )[drawing_id]


@pytest.fixture()
def fabs_quality():
    """The FABS reading, whose recorded expectations include a MEMBER-keyed one for mark `041`."""
    return _qualities("fabs", "D-FABS")


@pytest.fixture()
def structure_quality():
    """The S401 reading, whose recorded expectations are CONNECTION-keyed by detail reference."""
    return _qualities("structure", "D-S401")


# ======================================================================================
# 1-2 — the two namespaces cannot answer for each other.
# ======================================================================================
class TestTheNamespacesAreSeparate:
    def test_a_members_expectation_cannot_qualify_a_connection_with_the_same_spelling(self,
                                                                                     fabs_quality):
        """The exact Stage 4A collision: mark `041`'s bolt group, asked of a CONNECTION whose
        detail reference is `041`."""
        assert fabs_quality.status_for(eq.ADDRESS_MEMBER_MARK, 34, "041",
                                       eq.FIELD_BOLT_GROUP) == eq.NOT_IN_CAPTURE   # the member
        assert fabs_quality.status_for(eq.ADDRESS_CONNECTION_DETAIL, 34, "041",
                                       eq.FIELD_BOLT_GROUP) == eq.NOT_EVALUATED    # the connection
        # …and the raw, untyped lookup is what used to conflate them.
        assert fabs_quality.status_of(34, "041", eq.FIELD_BOLT_GROUP) == eq.NOT_IN_CAPTURE

    def test_a_connection_expectation_cannot_qualify_a_member_lookup(self, structure_quality):
        """The S401 expectation for detail `29/S102` is not a member's status."""
        assert structure_quality.status_for(eq.ADDRESS_CONNECTION_DETAIL, 12, "29/S102",
                                            eq.FIELD_BOLT_SIZES) == eq.DISAGREES
        assert structure_quality.status_for(eq.ADDRESS_MEMBER_MARK, 12, "29/S102",
                                            eq.FIELD_BOLT_SIZES) == eq.NOT_EVALUATED


# ======================================================================================
# 3-4 — the kinds are declared, and everything else fails closed.
# ======================================================================================
class TestKindsAreDeclaredAndFailClosed:
    def test_every_assessed_field_declares_a_kind(self):
        for field in eq.EVIDENCE_FIELDS:
            assert eq.field_address_kind(field) in eq.ADDRESS_KINDS, field
        assert eq.field_address_kind("not_a_field") is None

    def test_the_kind_is_declared_not_inferred_from_the_string(self):
        """Two fields whose addresses are both the plain string `041` resolve differently, purely
        because of the DECLARED kind — nothing here reads the string's shape."""
        quality = _qualities("fabs", "D-FABS")
        assert eq.field_address_kind(eq.FIELD_BOLT_GROUP) == eq.ADDRESS_MEMBER_MARK
        assert eq.field_address_kind(eq.FIELD_BOLT_SIZES) == eq.ADDRESS_CONNECTION_DETAIL
        assert quality.status_for(eq.ADDRESS_MEMBER_MARK, 34, "041",
                                  eq.FIELD_BOLT_SIZES) == eq.NOT_EVALUATED

    def test_a_correctly_typed_and_matched_expectation_still_resolves(self, structure_quality):
        assert structure_quality.status_for(eq.ADDRESS_CONNECTION_DETAIL, 12, "29/S102",
                                            eq.FIELD_BOLT_SIZES) == eq.DISAGREES
        assert structure_quality.status_for(eq.ADDRESS_CONNECTION_DETAIL, 12, "21/S101",
                                            eq.FIELD_BOLT_SIZES) == eq.AGREES

    def test_a_missing_unknown_or_mismatched_kind_is_not_evaluated(self, structure_quality):
        for kind in (None, "", "SOMETHING_ELSE"):
            assert structure_quality.status_for(kind, 12, "29/S102",
                                                eq.FIELD_BOLT_SIZES) == eq.NOT_EVALUATED
        # a field nobody assesses has no kind at all
        assert structure_quality.status_for(eq.ADDRESS_CONNECTION_DETAIL, 12, "29/S102",
                                            "an_unassessed_field") == eq.NOT_EVALUATED


# ======================================================================================
# 5 — the project scope boundary is untouched.
# ======================================================================================
class TestProjectScopeIsUnchanged:
    def test_a_scoped_set_still_fails_closed(self):
        pages = sarsfield_documents()["structure"]
        sets = (eq.SourceExpectationSet(identity=eq.reading_identity(pages), expectations=(),
                                        project_id="P-1"),)
        assert eq.assess(pages, sets, project_id="P-1").evaluated is True
        assert eq.assess(pages, sets, project_id="P-2").evaluated is False
        assert eq.assess(pages, sets, project_id=None).evaluated is False


# ======================================================================================
# 6 — the note states only what the data establishes.
# ======================================================================================
class TestTheNoteWording:
    def _quality(self, *, evaluated, status=eq.AGREES):
        outcome = eq.ExpectationOutcome(
            eq.SourceExpectation(page=5, mark="VIEW B-B", field=eq.FIELD_BOLT_SIZES,
                                 expected=None, source="x"), None, status)
        return eq.EvidenceQuality(identity="i", evaluated=evaluated, outcomes=(outcome,))

    def test_a_mismatched_address_is_not_blamed_on_the_drawing(self):
        """The comparison EXISTS for this drawing; the VALUE has no address to be compared at.

        Stage 4F made the cause precise: a missing page/reference is now named as such, and the
        drawing is still not blamed for it."""
        note = pdf_generator._assessment_note(self._quality(evaluated=True), None, None)
        assert "is not recorded" in note and "unverified" in note
        assert "no recorded comparison exists for this drawing" not in note
        # an address that simply is not in the set still reads as the value-level case
        unmatched = pdf_generator._assessment_note(self._quality(evaluated=True), 99, "VIEW Z-Z")
        assert "no comparison applies to this value" in unmatched

    def test_an_unevaluated_reading_may_state_its_own_established_cause(self):
        """`evaluated` False IS a fact this object carries, so the cause may be stated."""
        unevaluated = eq.EvidenceQuality(identity="i", evaluated=False, outcomes=())
        note = pdf_generator._assessment_note(unevaluated, 5, "VIEW B-B")
        assert "no recorded comparison exists for this drawing" in note
        assert "unverified" in note

    def test_a_mixed_card_states_no_cause_at_all(self):
        note = pdf_generator._assessment_note(self._quality(evaluated=True, status=eq.DISAGREES),
                                              5, "VIEW B-B")
        assert eq.qualification(eq.DISAGREES) in note
        assert "no recorded comparison" not in note

    def test_the_note_names_only_the_fields_a_connection_address_carries(self):
        """A member-keyed field is not this card's to state — naming it as NOT COMPARED would
        read as a gap in the CONNECTION's evidence."""
        note = pdf_generator._assessment_note(eq.NO_EVIDENCE, 5, "VIEW B-B")
        assert "Bolt group" not in note and "Assembly reference" not in note

    def test_no_status_is_ever_described_as_source_agreed(self):
        for evaluated in (True, False):
            note = pdf_generator._assessment_note(self._quality(evaluated=evaluated), None, None)
            assert eq.qualification(eq.AGREES) not in note
            assert "NOT COMPARED" in note


# ======================================================================================
# 7 — the member-level path resolves only the right member.
# ======================================================================================
class TestMemberLevelResolution:
    def test_the_member_path_resolves_the_members_own_expectation(self, fabs_quality):
        assert fabs_quality.status_for(eq.ADDRESS_MEMBER_MARK, 34, "041",
                                       eq.FIELD_BOLT_GROUP) == eq.NOT_IN_CAPTURE

    def test_a_wrong_mark_or_page_resolves_nothing(self, fabs_quality):
        assert fabs_quality.status_for(eq.ADDRESS_MEMBER_MARK, 34, "999",
                                       eq.FIELD_BOLT_GROUP) == eq.NOT_EVALUATED
        assert fabs_quality.status_for(eq.ADDRESS_MEMBER_MARK, 99, "041",
                                       eq.FIELD_BOLT_GROUP) == eq.NOT_EVALUATED

    def test_a_member_result_does_not_leak_to_another_member(self, fabs_quality):
        """Mark 043's own sheet DOES state a bolt group, which the capture recorded — so 043
        resolves AGREES while 041 resolves NOT_IN_CAPTURE. Each mark gets its OWN status; neither
        borrows the other's."""
        assert fabs_quality.status_for(eq.ADDRESS_MEMBER_MARK, 36, "043",
                                       eq.FIELD_BOLT_GROUP) == eq.AGREES
        assert fabs_quality.status_for(eq.ADDRESS_MEMBER_MARK, 34, "041",
                                       eq.FIELD_BOLT_GROUP) == eq.NOT_IN_CAPTURE

    def test_this_does_not_establish_a006_membership(self):
        """The member-level path states a FIELD's status. It says nothing about which assembly a
        mark belongs to — 041 and 043 remain UNRESOLVED for A006."""
        from app.cad_engine.assembly_membership import (
            ASSEMBLY_MEMBERSHIP_UNRESOLVED, MEMBERSHIP_NO_ASSEMBLY_REFERENCE, assembly_membership,
        )

        for mark in ("041", "043"):
            result = assembly_membership(mark, "A006", sarsfield_documents()["fabs"])
            assert result.state == ASSEMBLY_MEMBERSHIP_UNRESOLVED
            assert result.reason == MEMBERSHIP_NO_ASSEMBLY_REFERENCE


# ======================================================================================
# 8-9 — the accepted surfaces stay consistent, and gaps stay evidence-backed.
# ======================================================================================
class TestTheAcceptedSurfaces:
    def test_the_row_label_matches_the_stage_3_and_stage_4_vocabulary(self, structure_quality):
        from app.production_connection_review import _evidence_quality_rows

        extraction = SimpleNamespace(source_drawing_id="D-S401", source_page=12,
                                     detail_reference="29/S102")
        candidate = SimpleNamespace(review_package_id="RP-0001",
                                    package=SimpleNamespace(extraction=extraction))
        reconstruction = SimpleNamespace(
            drawing_id="D-S401", project_id=PROJECT,
            accumulated=SimpleNamespace(pages=sarsfield_documents()["structure"]),
            workflow=SimpleNamespace(collection=SimpleNamespace(candidates=[candidate])))
        rows = _evidence_quality_rows(reconstruction, PROJECT)
        status = next(s for pid, field, s, _, _ in rows
                      if pid == "RP-0001" and field == eq.FIELD_BOLT_SIZES)
        assert status == eq.DISAGREES
        assert pdf_generator._qualified("2× M16 Gr8.8", structure_quality, 12, "29/S102",
                                        eq.FIELD_BOLT_SIZES) == \
            f"2× M16 Gr8.8  [{eq.qualification(status)}]"

    def test_a_gap_row_is_still_evidence_backed_and_never_implies_absence(self, structure_quality):
        gap = pdf_generator._evidence_gap(eq.FIELD_BOLT_SIZES, structure_quality, 12, "29/S102")
        assert "does NOT show it is absent" in gap
        assert eq.qualification(eq.NOT_IN_CAPTURE) in gap
        # …and a field that is NOT a gap gets no such row: the caller's gate is the status.
        assert structure_quality.status_for(eq.ADDRESS_CONNECTION_DETAIL, 12, "21/S101",
                                            eq.FIELD_PLATE_THICKNESS) != eq.NOT_IN_CAPTURE


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(pytest.main([__file__, "-q"]))
