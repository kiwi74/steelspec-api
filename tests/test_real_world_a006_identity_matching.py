"""A006 PROVISIONAL CROSS-DRAWING IDENTITY MATCHING.

WHAT THIS PROVES
================
Differently-labelled marks can be proposed as the same physical item, with page-level
evidence, an explicit review status, a human decision and an append-only audit trail. A
provisional match is never engineering-confirmed or independently verified. A contradiction
or missing counterpart stays visible. Review decisions are separate from the frozen design
generation and cannot change it. Fabrication sources are refused as design-side evidence.

The design-side evidence is the permitted structural set. The shop-side evidence is FABS,
registered FABRICATION_COMPARISON. No ASSY/GA fact is used.
"""
from __future__ import annotations

import dataclasses
import inspect
import json
import os
from pathlib import Path

os.environ.setdefault("SUPABASE_URL", "https://a006-identity.test.supabase.co")
os.environ.setdefault(
    "SUPABASE_SERVICE_ROLE_KEY", "a006-identity-placeholder-not-a-credential")

import pytest  # noqa: E402

from app.cad_engine.a006_design_generation import (  # noqa: E402
    AdmittedDesignSource,
    design_source_schedule_for_project,
    generation_fingerprint,
)
from app.cad_engine.a006_identity_matching import (  # noqa: E402
    ASSESSMENT_CONTRADICTED,
    ASSESSMENT_INSUFFICIENT_EVIDENCE,
    ASSESSMENT_NO_DESIGN_COUNTERPART,
    ASSESSMENT_NO_SHOP_COUNTERPART,
    ASSESSMENT_SECTION_AND_DETAIL_COMPATIBLE,
    CONFIDENCE_LOW,
    CONFIDENCE_MEDIUM,
    CONFIDENCE_NONE,
    EVIDENCE_CONNECTION,
    EVIDENCE_DETAIL_REFERENCE,
    EVIDENCE_DRAWING_SCHEDULE,
    EVIDENCE_LENGTH,
    EVIDENCE_QUANTITY,
    EVIDENCE_SECTION,
    REFUSED_CONTRADICTION,
    REFUSED_DESIGN_SOURCE_NOT_ADMITTED,
    REFUSED_GENERATION_MISMATCH,
    REFUSED_INITIAL_STATUS,
    REFUSED_NO_CONFIRMING_EVIDENCE,
    REFUSED_NOT_PROPOSED,
    REFUSED_PAGE_OUT_OF_RANGE,
    REFUSED_PROPOSAL_UNSUPPORTED,
    REFUSED_ROLE_INELIGIBLE,
    REFUSED_SHOP_SOURCE_ADMITTED,
    REFUSED_SOURCE_UNREGISTERED,
    SIDE_DESIGN,
    SIDE_SHOP,
    STATUS_AMBIGUOUS,
    STATUS_CONFIRMED,
    STATUS_PROVISIONAL,
    STATUS_REJECTED,
    A006IdentityReview,
    IdentityMatchRefused,
    MatchEvidence,
    MatchSide,
    confirm_match,
    correct_match,
    defer_match,
    propose_match,
    reject_match,
    seed_a006_identity_hypotheses,
)
from app.cad_engine.a006_source_registry import (  # noqa: E402
    FABRICATION_COMPARISON_SOURCE_ID,
    RegisteredSource,
    SourceRegistry,
)
from tests.test_real_world_a006_source_role_gate import (  # noqa: E402
    FABS,
    PROJECT,
    STRUCTURAL,
    build_store,
    synthetic_page,
)

STRUCTURAL_ID = STRUCTURAL.source_id
FABS_ID = FABRICATION_COMPARISON_SOURCE_ID


@pytest.fixture(scope="module")
def generation():
    """A frozen design-source generation that admits the structural source only."""
    store = build_store([
        {"source": STRUCTURAL, "document_id": "doc-structural",
         "drawing_id": "drawing-structural",
         "pages": [synthetic_page(1, [], drawing_number="SYNTHETIC-STRUCT.01")]},
    ])
    return design_source_schedule_for_project(
        PROJECT, "A006", repository=store)


@pytest.fixture(scope="module")
def review(generation):
    return seed_a006_identity_hypotheses(generation=generation)


def _by_id(review, match_id):
    return review.match(match_id)


def synthetic_provisional(generation):
    """A clearly synthetic provisional match, used only to exercise review operations.

    The A006 seed itself has no provisional match after the evidence corrections; this
    fixture does not alter the seed or the official review artifacts.
    """
    return propose_match(
        match_id="synthetic-provisional",
        hypothesis="SYNTHETIC TEST MATCH — not an A006 finding",
        design_side=MatchSide(
            source_id=STRUCTURAL_ID, role="DESIGN_STRUCTURAL",
            drawing_number="S101", page_number=4, revision="F",
            original_mark="B8", section="230PFC"),
        shop_side=MatchSide(
            source_id=FABS_ID, role="FABRICATION_COMPARISON",
            drawing_number="055X", page_number=45, revision="2",
            original_mark="055X", section="230x75PFC",
            length_mm=8314, quantity=1),
        proposed_corresponding_mark="055X",
        evidence=(
            MatchEvidence(
                side=SIDE_DESIGN, source_id=STRUCTURAL_ID, role="DESIGN_STRUCTURAL",
                drawing_number="S101", page_number=4, revision="F",
                kind=EVIDENCE_DRAWING_SCHEDULE,
                statement="SYNTHETIC: schedule evidence.",
                value="230PFC", supports_confirmation=True),
            MatchEvidence(
                side=SIDE_SHOP, source_id=FABS_ID, role="FABRICATION_COMPARISON",
                drawing_number="055X", page_number=45, revision="2",
                kind=EVIDENCE_SECTION, statement="SYNTHETIC: shop section.",
                value="230x75PFC", supports_confirmation=False),
        ),
        rationale=("SYNTHETIC TEST ONLY.",),
        contradictions=(), missing_evidence=(),
        assessment=ASSESSMENT_SECTION_AND_DETAIL_COMPATIBLE,
        confidence=CONFIDENCE_MEDIUM,
        confidence_basis="Synthetic test fixture.",
        generation=generation, recorded_on="2026-10-30",
    )


# ======================================================================================
# 1. The seed: provisional vs ambiguous, evidence, no direct links.
# ======================================================================================
def test_seed_has_no_provisional_matches_and_six_ambiguous_items(review):
    assert review.provisional == ()
    assert {match.match_id for match in review.ambiguous} == {
        "a006-id-b8-055x",
        "a006-id-b16-cl006",
        "a006-id-b6-054x",
        "a006-id-pl032-unresolved",
        "a006-id-pl052-unresolved",
        "a006-id-c1-89x6-unresolved",
    }
    assert review.confirmed == ()
    assert review.rejected == ()


def test_b8_is_ambiguous_because_detail_30_is_the_c1_connection(review):
    match = _by_id(review, "a006-id-b8-055x")
    assert match.status == STATUS_AMBIGUOUS
    assert match.assessment == ASSESSMENT_INSUFFICIENT_EVIDENCE
    assert match.original_marks == ("B8", "055X")
    assert match.proposed_corresponding_mark == "055X"
    assert match.design_side.section == "230PFC"
    assert match.shop_side.section == "230x75PFC"
    assert match.shop_side.length_mm == 8314
    assert match.shop_side.quantity == 1
    assert any(item.value == "30/S401 at B8" for item in match.evidence)
    assert any("89x6 SHS" in item.statement for item in match.evidence)
    assert all(item.direct_link is False for item in match.evidence)
    assert any("detail 29 is the B1/B2 brace" in text
               for text in match.contradictions)
    assert any("connection geometry does not match" in text
               for text in match.contradictions)


def test_b16_cl006_is_ambiguous_and_contradicted_by_geometry(review):
    match = _by_id(review, "a006-id-b16-cl006")
    assert match.status == STATUS_AMBIGUOUS
    assert match.assessment == ASSESSMENT_CONTRADICTED
    assert match.original_marks == ("B16", "CL006")
    assert match.design_side.section == "75x5 SHS"
    assert match.shop_side.section == "75x5.0SHS"
    assert match.shop_side.length_mm == 150
    assert match.shop_side.quantity == 2
    assert any("250x240x10 end plate" in text for text in match.contradictions)
    assert any("two 150 mm CL006 cleats" in text for text in match.contradictions)
    schedule_sheets = {
        item.drawing_number for item in match.evidence
        if item.value == "75x5 SHS" and item.kind == EVIDENCE_DRAWING_SCHEDULE
    }
    assert schedule_sheets == {"S101", "S102", "S103"}
    assert not any("75x6" in text or "capture-conflicted" in text
                   for text in match.contradictions)


def test_b6_054x_is_ambiguous_not_provisional(review):
    match = _by_id(review, "a006-id-b6-054x")
    assert match.status == STATUS_AMBIGUOUS
    assert match.assessment == ASSESSMENT_CONTRADICTED
    assert match.confidence == CONFIDENCE_LOW
    assert match.design_side.original_mark == "B6"
    assert match.design_side.section == "250PFC"
    assert match.shop_side.original_mark == "054x"
    assert match.proposed_corresponding_mark == "054X"
    # The schedule is now correct on every sheet, and the obsolete 200PFC
    # "capture conflict" is not carried as a contradiction.
    schedule_sheets = {
        item.drawing_number for item in match.evidence
        if item.value == "250PFC" and item.kind == EVIDENCE_DRAWING_SCHEDULE
    }
    assert schedule_sheets == {"S101", "S102", "S103"}
    assert any("B6 = 250PFC" in text for text in match.rationale)
    assert not any("B6 = 200PFC" in text for text in match.contradictions)
    assert not any("capture conflict" in text for text in match.contradictions)
    assert any("250PFC" in text for text in match.contradictions)
    assert any("82x10PL" in text for text in match.contradictions)
    assert any("600 CRS" in text for text in match.contradictions)
    assert "250 PFC" in match.hypothesis


def test_pl032_and_pl052_have_no_invented_structural_counterpart(review):
    pl032 = _by_id(review, "a006-id-pl032-unresolved")
    pl052 = _by_id(review, "a006-id-pl052-unresolved")
    for match, mark, section in (
        (pl032, "PL032", "82x10PL"),
        (pl052, "PL052", "180x10FL"),
    ):
        assert match.status == STATUS_AMBIGUOUS
        assert match.design_side is None
        assert match.shop_side.original_mark == mark
        assert match.shop_side.section == section
        assert match.proposed_corresponding_mark is None
        assert match.assessment == ASSESSMENT_NO_DESIGN_COUNTERPART
        assert match.confidence == CONFIDENCE_NONE
        assert match.missing_evidence


def test_c1_89x6_remains_unresolved(review):
    match = _by_id(review, "a006-id-c1-89x6-unresolved")
    assert match.status == STATUS_AMBIGUOUS
    assert match.shop_side is None
    assert match.design_side.original_mark == "C1"
    assert match.design_side.section == "89x6 SHS"
    assert match.proposed_corresponding_mark is None
    assert match.assessment == ASSESSMENT_NO_SHOP_COUNTERPART
    assert any("30/S102 C1 89x6 SHS" == item.value for item in match.evidence)
    schedule_sheets = {
        item.drawing_number for item in match.evidence
        if item.value == "89x6 SHS" and item.kind == EVIDENCE_DRAWING_SCHEDULE
    }
    assert schedule_sheets == {"S100", "S101", "S102", "S103"}
    assert not any("S401/S402 contain no 89x6 SHS" in item.statement
                   for item in match.evidence)


def test_no_seed_match_is_provisional_confirmed_or_verified(review):
    assert review.provisional == ()
    for match in review.matches:
        assert match.status in (STATUS_AMBIGUOUS, STATUS_REJECTED)
        assert match.engineering_confirmed is False
        assert match.independently_verified is False
        assert match.design_generation_impact == "NONE"
    view = review.as_review_view()
    assert view["engineering_confirmed_matches"] == 0
    assert view["independent_verification"] is False
    assert view["fabrication_ready"] is False
    assert view["design_generation_impact"] == "NONE"
    assert view["provisional_matches"] == 0
    assert view["status_counts"][STATUS_AMBIGUOUS] == 6


def test_a_synthetic_provisional_match_is_not_engineering_confirmed(generation):
    match = synthetic_provisional(generation)
    assert match.status == STATUS_PROVISIONAL
    assert match.engineering_confirmed is False
    assert match.independently_verified is False
    assert match.design_generation_impact == "NONE"
    view = A006IdentityReview(
        matches=(match,), generation_fingerprint=generation_fingerprint(generation),
        notes=()).as_review_view()
    assert view["provisional_matches"] == 1
    assert view["engineering_confirmed_matches"] == 0


def test_review_view_is_json_serialisable(review):
    encoded = json.dumps(review.as_review_view(), sort_keys=True)
    assert "a006-id-b8-055x" in encoded
    assert json.loads(encoded)["status_counts"][STATUS_AMBIGUOUS] == 6


# ======================================================================================
# 2. Reviewer decisions: confirm, reject, correct, defer.
# ======================================================================================
def test_confirm_records_the_decision_on_a_synthetic_provisional(generation):
    before = generation_fingerprint(generation)
    match = synthetic_provisional(generation)
    confirmed = confirm_match(
        match, reviewer="engineer-a", recorded_on="2026-10-30",
        note="SYNTHETIC test confirmation only.",
    )
    assert confirmed.status == STATUS_CONFIRMED
    assert confirmed.engineering_confirmed is True
    assert confirmed.independently_verified is False
    assert confirmed.original_marks == ("B8", "055X")
    assert confirmed.proposed_corresponding_mark == "055X"
    assert [entry.action for entry in confirmed.audit] == ["PROPOSED", "CONFIRMED"]
    assert confirmed.audit[-1].reviewer == "engineer-a"
    assert confirmed.audit[-1].previous_status == STATUS_PROVISIONAL
    assert generation_fingerprint(generation) == before

    review = A006IdentityReview(
        matches=(match,), generation_fingerprint=before, notes=())
    updated = review.with_match(confirmed)
    assert len(updated.confirmed) == 1
    assert len(updated.provisional) == 0
    assert updated.as_review_view()["engineering_confirmed_matches"] == 1


def test_a_proposal_cannot_start_confirmed_or_provisional_when_contradicted(generation):
    with pytest.raises(IdentityMatchRefused) as raised:
        propose_match(
            match_id="starts-confirmed",
            design_side=MatchSide(
                source_id=STRUCTURAL_ID, role="DESIGN_STRUCTURAL",
                drawing_number="S101", page_number=4, revision="F",
                original_mark="B8", section="230PFC"),
            shop_side=MatchSide(
                source_id=FABS_ID, role="FABRICATION_COMPARISON",
                drawing_number="055X", page_number=45, revision="2",
                original_mark="055X", section="230x75PFC"),
            proposed_corresponding_mark="055X",
            evidence=(), rationale=(), contradictions=(), missing_evidence=(),
            assessment="SECTION_AND_DETAIL_COMPATIBLE", confidence="LOW",
            confidence_basis="test", status=STATUS_CONFIRMED,
            generation=generation, recorded_on="2026-10-30",
        )
    assert raised.value.code == REFUSED_INITIAL_STATUS

    with pytest.raises(IdentityMatchRefused) as raised:
        propose_match(
            match_id="starts-provisional-contradicted",
            design_side=MatchSide(
                source_id=STRUCTURAL_ID, role="DESIGN_STRUCTURAL",
                drawing_number="S101", page_number=4, revision="F",
                original_mark="B6", section="200PFC"),
            shop_side=MatchSide(
                source_id=FABS_ID, role="FABRICATION_COMPARISON",
                drawing_number="054x", page_number=44, revision="2",
                original_mark="054x", section="250x90PFC"),
            proposed_corresponding_mark="054X",
            evidence=(), rationale=(), contradictions=("B6 = 200PFC",),
            missing_evidence=(), assessment="CONTRADICTED", confidence="LOW",
            confidence_basis="test", status=STATUS_PROVISIONAL,
            generation=generation, recorded_on="2026-10-30",
        )
    assert raised.value.code == REFUSED_INITIAL_STATUS


def test_confirm_refuses_section_similarity_alone(generation):
    match = propose_match(
        match_id="section-only",
        design_side=MatchSide(
            source_id=STRUCTURAL_ID, role="DESIGN_STRUCTURAL",
            drawing_number="S101", page_number=4, revision="F",
            original_mark="B16", section="75x5 SHS"),
        shop_side=MatchSide(
            source_id=FABS_ID, role="FABRICATION_COMPARISON",
            drawing_number="055X", page_number=45, revision="2",
            original_mark="CL006", section="75x5.0SHS"),
        proposed_corresponding_mark="CL006",
        evidence=(
            MatchEvidence(
                side=SIDE_DESIGN, source_id=STRUCTURAL_ID, role="DESIGN_STRUCTURAL",
                drawing_number="S101", page_number=4, revision="F",
                kind=EVIDENCE_SECTION, statement="Section text is similar.",
                value="75x5 SHS", supports_confirmation=False),
            MatchEvidence(
                side=SIDE_SHOP, source_id=FABS_ID, role="FABRICATION_COMPARISON",
                drawing_number="055X", page_number=45, revision="2",
                kind=EVIDENCE_SECTION, statement="Shop section is similar.",
                value="75x5.0SHS", supports_confirmation=False),
        ),
        rationale=("Only section text is similar.",),
        contradictions=(), missing_evidence=("No detail/location evidence.",),
        assessment="SECTION_AND_DETAIL_COMPATIBLE", confidence="LOW",
        confidence_basis="Section similarity only.",
        generation=generation, recorded_on="2026-10-30",
    )
    with pytest.raises(IdentityMatchRefused) as raised:
        confirm_match(match, reviewer="engineer-a", recorded_on="2026-10-30",
                      note="Attempted confirmation.")
    assert raised.value.code == REFUSED_NO_CONFIRMING_EVIDENCE


def test_confirm_b6_ambiguous_is_refused(review):
    with pytest.raises(IdentityMatchRefused) as raised:
        confirm_match(review.match("a006-id-b6-054x"), reviewer="engineer-a",
                      recorded_on="2026-10-30", note="Attempted confirmation.")
    assert raised.value.code == REFUSED_CONTRADICTION


def test_reject_cl006_is_reversible_in_the_record_not_the_source(review):
    rejected = reject_match(
        review.match("a006-id-b16-cl006"),
        reviewer="engineer-b", recorded_on="2026-10-30",
        note="Section match is not accepted; the design mark remains B16.",
    )
    assert rejected.status == STATUS_REJECTED
    assert rejected.original_marks == ("B16", "CL006")
    assert rejected.proposed_corresponding_mark == "CL006"
    assert rejected.audit[-1].action == "REJECTED"
    with pytest.raises(IdentityMatchRefused) as raised:
        confirm_match(rejected, reviewer="engineer-a", recorded_on="2026-10-30",
                      note="Attempted confirmation of a rejected match.")
    assert raised.value.code == REFUSED_NOT_PROPOSED


def test_correct_changes_the_proposal_only_and_preserves_the_original(generation):
    original = synthetic_provisional(generation)
    corrected = correct_match(
        original, corrected_mark="055X-ALT",
        reviewer="engineer-b", recorded_on="2026-10-30",
        note="Proposed a different shop mark; source labels unchanged.",
    )
    assert corrected.status == STATUS_PROVISIONAL
    assert corrected.proposed_corresponding_mark == "055X-ALT"
    assert corrected.original_marks == ("B8", "055X")
    assert corrected.audit[-1].action == "CORRECTED"
    assert corrected.audit[-1].previous_proposed_mark == "055X"
    assert corrected.audit[-1].new_proposed_mark == "055X-ALT"
    with pytest.raises(IdentityMatchRefused) as raised:
        confirm_match(corrected, reviewer="engineer-a", recorded_on="2026-10-30",
                      note="The corrected proposal has no shop evidence.")
    assert raised.value.code == REFUSED_PROPOSAL_UNSUPPORTED


def test_defer_records_ambiguous_and_a_decision(review):
    deferred = defer_match(
        review.match("a006-id-b6-054x"),
        reviewer="engineer-c", recorded_on="2026-10-30",
        note="Deferred until the B6 schedule/detail contradiction is resolved.",
    )
    assert deferred.status == STATUS_AMBIGUOUS
    assert deferred.reviewer_decision == "DEFERRED"
    assert deferred.audit[-1].action == "DEFERRED"
    assert deferred.original_marks == ("B6", "054x")


def test_review_set_refuses_a_match_from_another_generation(review):
    foreign = dataclasses.replace(
        review.match("a006-id-b8-055x"), design_generation_fingerprint="0" * 64)
    with pytest.raises(IdentityMatchRefused) as raised:
        review.with_match(foreign)
    assert raised.value.code == REFUSED_GENERATION_MISMATCH


# ======================================================================================
# 3. The frozen generation is not touched; the review is not generation input.
# ======================================================================================
def test_review_decisions_do_not_mutate_the_frozen_generation(review, generation):
    before_mapping = generation.as_mapping()
    before_fingerprint = generation_fingerprint(generation)
    before_rows = generation.schedule.rows

    confirm_match(synthetic_provisional(generation), reviewer="e",
                  recorded_on="2026-10-30", note="synthetic confirm")
    cl006 = reject_match(review.match("a006-id-b16-cl006"), reviewer="e",
                         recorded_on="2026-10-30", note="reject")
    b6 = defer_match(review.match("a006-id-b6-054x"), reviewer="e",
                     recorded_on="2026-10-30", note="defer")
    corrected = correct_match(review.match("a006-id-pl032-unresolved"),
                              corrected_mark="PL032-ALT", reviewer="e",
                              recorded_on="2026-10-30", note="correct")
    updated = review.with_match(cl006).with_match(b6).with_match(corrected)

    assert generation.as_mapping() == before_mapping
    assert generation_fingerprint(generation) == before_fingerprint
    assert generation.schedule.rows == before_rows
    assert updated.as_review_view()["design_generation_impact"] == "NONE"
    assert all(match.design_generation_fingerprint == before_fingerprint
               for match in updated.matches)


def test_the_identity_module_does_not_import_comparison_or_the_schedule_compositor():
    source = Path(inspect.getfile(seed_a006_identity_hypotheses)).read_text()
    assert "a006_comparison" not in source
    assert "from app.cad_engine.assembly_schedule" not in source
    assert "compare_a006_generation" not in source


# ======================================================================================
# 4. Refusals: unregistered, role-ineligible, page range, gate admission.
# ======================================================================================
def test_an_unregistered_source_is_refused():
    with pytest.raises(IdentityMatchRefused) as raised:
        propose_match(
            match_id="unregistered",
            design_side=MatchSide(
                source_id="not-registered", role="DESIGN_STRUCTURAL",
                drawing_number="X", page_number=1, revision="A",
                original_mark="X1", section="100x10"),
            shop_side=None,
            proposed_corresponding_mark=None,
            evidence=(), rationale=(), contradictions=(), missing_evidence=(),
            assessment="NO_SHOP_COUNTERPART", confidence="NONE",
            confidence_basis="test", recorded_on="2026-10-30",
        )
    assert raised.value.code == REFUSED_SOURCE_UNREGISTERED


def test_fabrication_evidence_cannot_be_a_design_side_source():
    with pytest.raises(IdentityMatchRefused) as raised:
        propose_match(
            match_id="fab-as-design",
            design_side=MatchSide(
                source_id=FABS_ID, role="FABRICATION_COMPARISON",
                drawing_number="054x", page_number=44, revision="2",
                original_mark="054x", section="250x90PFC"),
            shop_side=None,
            proposed_corresponding_mark=None,
            evidence=(), rationale=(), contradictions=(), missing_evidence=(),
            assessment="NO_SHOP_COUNTERPART", confidence="NONE",
            confidence_basis="test", recorded_on="2026-10-30",
        )
    assert raised.value.code == REFUSED_ROLE_INELIGIBLE


def test_design_evidence_cannot_be_a_shop_side_source():
    with pytest.raises(IdentityMatchRefused) as raised:
        propose_match(
            match_id="design-as-shop",
            design_side=None,
            shop_side=MatchSide(
                source_id=STRUCTURAL_ID, role="DESIGN_STRUCTURAL",
                drawing_number="S101", page_number=4, revision="F",
                original_mark="B8", section="230PFC"),
            proposed_corresponding_mark=None,
            evidence=(), rationale=(), contradictions=(), missing_evidence=(),
            assessment="NO_DESIGN_COUNTERPART", confidence="NONE",
            confidence_basis="test", recorded_on="2026-10-30",
        )
    assert raised.value.code == REFUSED_ROLE_INELIGIBLE


def test_a_page_beyond_the_registered_count_is_refused():
    with pytest.raises(IdentityMatchRefused) as raised:
        propose_match(
            match_id="page-too-far",
            design_side=MatchSide(
                source_id=STRUCTURAL_ID, role="DESIGN_STRUCTURAL",
                drawing_number="S999", page_number=STRUCTURAL.page_count + 1,
                revision="A", original_mark="X1", section="100x10"),
            shop_side=None,
            proposed_corresponding_mark=None,
            evidence=(), rationale=(), contradictions=(), missing_evidence=(),
            assessment="NO_SHOP_COUNTERPART", confidence="NONE",
            confidence_basis="test", recorded_on="2026-10-30",
        )
    assert raised.value.code == REFUSED_PAGE_OUT_OF_RANGE


def test_a_design_source_not_admitted_to_generation_is_refused(generation):
    synthetic = RegisteredSource(
        source_id="test-design-not-admitted",
        file_name="synthetic-design.pdf",
        content_sha256="a" * 64,
        byte_size=10,
        page_count=1,
        role="DESIGN_ARCHITECTURAL",
        description="SYNTHETIC TEST SOURCE",
    )
    registry = SourceRegistry((synthetic, FABS))
    with pytest.raises(IdentityMatchRefused) as raised:
        propose_match(
            match_id="not-admitted",
            design_side=MatchSide(
                source_id=synthetic.source_id, role=synthetic.role,
                drawing_number="X", page_number=1, revision="A",
                original_mark="X1", section="100x10"),
            shop_side=MatchSide(
                source_id=FABS_ID, role=FABS.role,
                drawing_number="055X", page_number=45, revision="2",
                original_mark="055X", section="230x75PFC"),
            proposed_corresponding_mark="055X",
            evidence=(), rationale=(), contradictions=(), missing_evidence=(),
            assessment="SECTION_AND_DETAIL_COMPATIBLE", confidence="LOW",
            confidence_basis="test", registry=registry, generation=generation,
            recorded_on="2026-10-30",
        )
    assert raised.value.code == REFUSED_DESIGN_SOURCE_NOT_ADMITTED


def test_a_shop_source_admitted_to_generation_is_refused(generation):
    forged_shop_source = AdmittedDesignSource(
        document_id="doc-forged", drawing_id="drawing-forged",
        drawing_set_id="set-forged", source_id=FABS_ID, file_name=FABS.file_name,
        role=FABS.role, content_sha256=FABS.content_sha256,
        page_count=FABS.page_count, pages=(), drawing_number=None,
        revision_label=None, registry_revision_label=FABS.revision_label,
        peer_set=None,
    )
    forged = dataclasses.replace(
        generation,
        admitted_sources=generation.admitted_sources + (forged_shop_source,),
    )
    with pytest.raises(IdentityMatchRefused) as raised:
        propose_match(
            match_id="shop-admitted",
            design_side=MatchSide(
                source_id=STRUCTURAL_ID, role="DESIGN_STRUCTURAL",
                drawing_number="S101", page_number=4, revision="F",
                original_mark="B8", section="230PFC"),
            shop_side=MatchSide(
                source_id=FABS_ID, role=FABS.role,
                drawing_number="055X", page_number=45, revision="2",
                original_mark="055X", section="230x75PFC"),
            proposed_corresponding_mark="055X",
            evidence=(), rationale=(), contradictions=(), missing_evidence=(),
            assessment="SECTION_AND_DETAIL_COMPATIBLE", confidence="LOW",
            confidence_basis="test", generation=forged, recorded_on="2026-10-30",
        )
    assert raised.value.code == REFUSED_SHOP_SOURCE_ADMITTED


# ======================================================================================
# 5. Original labels and provenance survive every operation.
# ======================================================================================
def test_provenance_records_registered_hashes_and_source_roles(review):
    match = review.match("a006-id-b8-055x")
    assert any(STRUCTURAL.content_sha256 in item for item in match.provenance)
    assert any(FABS.content_sha256 in item for item in match.provenance)
    assert match.design_side.role == "DESIGN_STRUCTURAL"
    assert match.shop_side.role == "FABRICATION_COMPARISON"


def test_original_marks_never_change_across_review_operations(review):
    original = review.match("a006-id-b16-cl006")
    assert original.original_marks == ("B16", "CL006")
    with pytest.raises(IdentityMatchRefused):
        confirm_match(original, reviewer="e", recorded_on="2026-10-30",
                      note="confirm")
    rejected = reject_match(original, reviewer="e", recorded_on="2026-10-30",
                            note="reject")
    assert rejected.original_marks == ("B16", "CL006")
    corrected = correct_match(original, corrected_mark="CL006-ALT", reviewer="e",
                              recorded_on="2026-10-30", note="correct")
    assert corrected.original_marks == ("B16", "CL006")
    deferred = defer_match(original, reviewer="e", recorded_on="2026-10-30",
                           note="defer")
    assert deferred.original_marks == ("B16", "CL006")
