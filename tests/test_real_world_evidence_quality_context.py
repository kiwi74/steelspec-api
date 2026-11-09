"""STAGE 1 — THE READ-ONLY EVIDENCE-QUALITY CONTEXT.

WHAT THIS PROVES
================
`quality_for_reconstruction` compares ONE reconstruction's accumulated reading against the
expectations recorded for THAT reading, keyed by the drawing id the connection packages carry. It
proves the mapping is content-addressed and fail-closed:

  * a valid project/drawing identity resolves the Sarsfield statuses for the Sarsfield reading;
  * another drawing, an unregistered drawing, or a renamed one is NOT_EVALUATED — never AGREES;
  * a caller that names no project cannot resolve a project-scoped expectation set;
  * a page/detail that only LOOKS like another drawing's never inherits that drawing's statuses;
  * identical inputs give identical mappings, and nothing the caller passed is mutated.

A passing test here says the COMPARISON was placed correctly. It says nothing about whether any
engineering detail is right: AGREES would still be one recorded comparison that matched.

READ-ONLY: no capture, source PDF, production data, credential, permission or migration is touched.
"""
from __future__ import annotations

import copy
import os
from types import SimpleNamespace

os.environ.setdefault("SUPABASE_URL", "https://evidence-quality-context.test.supabase.co")
os.environ.setdefault("SUPABASE_SERVICE_ROLE_KEY", "evidence-quality-context-placeholder-not-credential")

import pytest  # noqa: E402

from app.accuracy.sarsfield_set import sarsfield_documents  # noqa: E402
from app.validation import evidence_quality as eq  # noqa: E402
from app.validation.evidence_quality_context import (  # noqa: E402
    quality_for_extraction,
    quality_for_reconstruction,
)

S401_PAGE = 12
STRUCTURE = "structure"
FABS = "fabs"


def _reconstruction(pages, *, drawing_id="DRAW-1", project_id="P-1", **overrides):
    fields = dict(drawing_id=drawing_id, project_id=project_id,
                  accumulated=SimpleNamespace(pages=list(pages or ())))
    fields.update(overrides)
    return SimpleNamespace(**fields)


def _extraction(*, drawing_id, page=S401_PAGE, detail_reference="29/S102"):
    return SimpleNamespace(source_drawing_id=drawing_id, source_page=page,
                           detail_reference=detail_reference)


def _scoped_set(project_id, expectations=()):
    return (eq.SourceExpectationSet(
        identity=eq.reading_identity(sarsfield_documents()[STRUCTURE]),
        expectations=tuple(expectations),
        project_id=project_id,
    ),)


# ======================================================================================
# A valid identity resolves the reading's own recorded statuses.
# ======================================================================================
class TestAValidIdentityResolves:
    def test_the_recorded_statuses_come_back_keyed_by_the_drawing(self):
        reconstruction = _reconstruction(sarsfield_documents()[STRUCTURE], drawing_id="DRAW-S401")
        qualities = quality_for_reconstruction(reconstruction, project_id="P-1")
        assert list(qualities) == ["DRAW-S401"]
        quality = qualities["DRAW-S401"]
        assert quality.evaluated is True
        assert quality.status_of(S401_PAGE, "29/S102", eq.FIELD_BOLT_SIZES) == eq.DISAGREES
        assert quality.status_of(S401_PAGE, "30/S102", eq.FIELD_CONNECTION_CONTENT) == eq.DISAGREES
        assert quality.status_of(S401_PAGE, "21/S101", eq.FIELD_BOLT_SIZES) == eq.AGREES

    def test_the_mapping_is_queried_through_the_package_address(self):
        reconstruction = _reconstruction(sarsfield_documents()[STRUCTURE], drawing_id="DRAW-S401")
        qualities = quality_for_reconstruction(reconstruction, project_id="P-1")
        found = quality_for_extraction(qualities, _extraction(drawing_id="DRAW-S401"))
        assert found is qualities["DRAW-S401"]
        assert found.status_of(S401_PAGE, "29/S102", eq.FIELD_BOLT_SIZES) == eq.DISAGREES

    def test_a_drawing_the_mapping_does_not_cover_fails_closed(self):
        qualities = quality_for_reconstruction(
            _reconstruction(sarsfield_documents()[STRUCTURE], drawing_id="DRAW-S401"),
            project_id="P-1")
        for address in (None, "", "DRAW-OTHER"):
            quality = quality_for_extraction(qualities, _extraction(drawing_id=address))
            assert quality is eq.NO_EVIDENCE
            assert quality.status_of(S401_PAGE, "29/S102", eq.FIELD_BOLT_SIZES) == eq.NOT_EVALUATED


# ======================================================================================
# Content decides, not the name, the number or the key.
# ======================================================================================
class TestIdentityIsContentAndNeverLeaks:
    def test_an_unregistered_drawing_is_not_evaluated(self):
        alien = [{"page_number": 1, "drawing_number": "ZZZ", "revision": "1",
                  "parse_failed": False, "raw_members": [], "raw_connections": []}]
        quality = quality_for_reconstruction(
            _reconstruction(alien, drawing_id="DRAW-ZZZ"), project_id="P-1")["DRAW-ZZZ"]
        assert quality.evaluated is False
        assert quality.status_of(1, "anything", eq.FIELD_BOLT_SIZES) == eq.NOT_EVALUATED

    def test_another_drawing_never_inherits_a_matching_address(self):
        """The FABS reading addressed at page 12 / 29/S102 must NOT pick up the S401 status: the
        reading is what is compared, never the position it is filed under. (The FABS reading IS
        evaluated — against ITS OWN recorded set — which is why the address, not `evaluated`,
        is what must be asserted here.)"""
        qualities = quality_for_reconstruction(
            _reconstruction(sarsfield_documents()[FABS], drawing_id="CLAIMED-AS-S401"),
            project_id="P-1")
        quality = qualities["CLAIMED-AS-S401"]
        assert quality.evaluated is True
        assert quality.status_of(S401_PAGE, "29/S102", eq.FIELD_BOLT_SIZES) == eq.NOT_EVALUATED
        assert quality.status_of(S401_PAGE, "29/S102", eq.FIELD_BOLT_SIZES) != eq.AGREES

    def test_a_renamed_reading_is_not_evaluated(self):
        renamed = [dict(page, drawing_number="RENAMED") for page in sarsfield_documents()[STRUCTURE]]
        quality = quality_for_reconstruction(_reconstruction(renamed), project_id="P-1")["DRAW-1"]
        assert quality.evaluated is False
        assert quality.status_of(S401_PAGE, "29/S102", eq.FIELD_BOLT_SIZES) == eq.NOT_EVALUATED

    def test_no_pages_at_all_is_empty_and_never_agreement(self):
        assert quality_for_reconstruction(_reconstruction([]), project_id="P-1")["DRAW-1"].evaluated is False
        assert quality_for_reconstruction(_reconstruction(None), project_id="P-1")["DRAW-1"] \
            .status_of(S401_PAGE, "29/S102", eq.FIELD_BOLT_SIZES) == eq.NOT_EVALUATED

    def test_no_drawing_id_has_nothing_to_address(self):
        assert quality_for_reconstruction(_reconstruction(sarsfield_documents()[STRUCTURE],
                                                        drawing_id=None), project_id="P-1") == {}


# ======================================================================================
# Project scope — Stage 0's rule, reached through this seam.
# ======================================================================================
class TestProjectScopeIsRespected:
    def test_a_missing_project_id_cannot_resolve_a_scoped_set(self):
        reconstruction = _reconstruction(sarsfield_documents()[STRUCTURE])
        scoped = _scoped_set("P-1")
        # The scoped set has no expectations, so a match would be visible as `evaluated`.
        assert quality_for_reconstruction(reconstruction, project_id=None,
                                          expectation_sets=scoped)["DRAW-1"].evaluated is False
        assert quality_for_reconstruction(reconstruction, project_id="P-2",
                                          expectation_sets=scoped)["DRAW-1"].evaluated is False
        assert quality_for_reconstruction(reconstruction, project_id="P-1",
                                          expectation_sets=scoped)["DRAW-1"].evaluated is True

    def test_a_mis_addressed_review_fails_closed(self):
        """The reconstruction says P-2; the caller says P-1 — neither is trusted."""
        reconstruction = _reconstruction(sarsfield_documents()[STRUCTURE],
                                         drawing_id="DRAW-1", project_id="P-2")
        quality = quality_for_reconstruction(reconstruction, project_id="P-1")["DRAW-1"]
        assert quality.evaluated is False
        assert quality.status_of(S401_PAGE, "29/S102", eq.FIELD_BOLT_SIZES) == eq.NOT_EVALUATED

    def test_a_project_id_of_the_wrong_type_is_refused(self):
        reconstruction = _reconstruction(sarsfield_documents()[STRUCTURE])
        with pytest.raises(TypeError):
            quality_for_reconstruction(reconstruction, project_id=5)


# ======================================================================================
# Determinism and purity.
# ======================================================================================
class TestDeterminismAndPurity:
    def test_repeated_calls_produce_identical_mappings(self):
        reconstruction = _reconstruction(sarsfield_documents()[STRUCTURE], drawing_id="DRAW-S401")
        first = quality_for_reconstruction(reconstruction, project_id="P-1")
        second = quality_for_reconstruction(reconstruction, project_id="P-1")
        assert first == second and first.keys() == second.keys()
        assert first["DRAW-S401"].outcomes == second["DRAW-S401"].outcomes

    def test_the_inputs_are_unchanged(self):
        pages = sarsfield_documents()[STRUCTURE]
        before = copy.deepcopy(pages)
        reconstruction = _reconstruction(pages, drawing_id="DRAW-S401")
        quality_for_reconstruction(reconstruction, project_id="P-1")
        assert pages == before, "the accumulated pages must not be mutated"
        assert reconstruction.accumulated.pages == before

    def test_the_mapping_is_the_callers_own_copy(self):
        """Mutating what is returned changes nothing the next call produces."""
        reconstruction = _reconstruction(sarsfield_documents()[STRUCTURE], drawing_id="DRAW-S401")
        first = quality_for_reconstruction(reconstruction, project_id="P-1")
        first.clear()
        assert list(quality_for_reconstruction(reconstruction, project_id="P-1")) == ["DRAW-S401"]


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(pytest.main([__file__, "-q"]))
