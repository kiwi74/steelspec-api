"""STAGE 2C-3 — SUPPLYING THE SOURCE-DISAGREEMENT MAPPING.

WHAT THIS PROVES
================
The mapping the four gate sites consume is now COMPUTED where the pages are: at the
reconstruction, from the accumulated reading, through the Stage 1 evidence-quality context — and
carried through resumption to `resolve_project_connection`:

  * only a recorded `DISAGREES` is carried — `AGREES`, `NOT_IN_CAPTURE`, `UNRESOLVED`,
    `NOT_EVALUATED` and a lookup miss are never turned into a contradiction;
  * each entry is scoped to the connection's OWN extraction address, so one connection's
    disagreement never lands on another connection of the same drawing;
  * a reading nobody registered is `NOT_EVALUATED` and produces an EMPTY mapping, which changes
    no decision;
  * the mapping survives the resume and reaches the workflow; the connection stays REVIEW;
  * a rebuilt package whose address CHANGED fails closed rather than inheriting a stale
    disagreement.

WHAT A PASSING TEST DOES NOT PROVE
==================================
Nothing about engineering correctness, and nothing about a real production project: the Sarsfield
sets are the only registered expectations, the mapping is EMPTY for every other project, and no
production expectation is created or broadened here.

READ-ONLY: no capture, source PDF, production data, credential, permission or migration is touched.
"""
from __future__ import annotations

import dataclasses
import os
from types import SimpleNamespace

os.environ.setdefault("SUPABASE_URL", "https://source-disagreement-supply.test.supabase.co")
os.environ.setdefault("SUPABASE_SERVICE_ROLE_KEY", "source-disagreement-supply-placeholder")

import pytest  # noqa: E402

from app.accuracy.sarsfield_set import sarsfield_documents  # noqa: E402
from app.cad_engine.automation_gate import (  # noqa: E402
    AUTOMATION_BLOCKER_SOURCE_DISAGREEMENT,
    AUTOMATION_DECISION_REVIEW,
)
from app.cad_engine.project_connection_review import extraction_address  # noqa: E402
from app.cad_engine.project_extraction_intake import intake_page_extractions  # noqa: E402
from app.cad_engine import resolution_rerun  # noqa: E402
from app.validation import evidence_quality as eq  # noqa: E402
from app.validation.evidence_quality_context import (  # noqa: E402
    quality_for_reconstruction,
    source_disagreements,
    source_disagreements_by_package,
)
from tests.test_project_workflow import (  # noqa: E402
    HUMAN_SUPPLIED_MEMBER_PLACEMENTS,
    HUMAN_SUPPLIED_MEMBER_ROWS,
    HUMAN_SUPPLIED_SECTION_MATCHER,
    _workflow_built,
)

STRUCTURE_DRAWING = "D-SARSFIELD-S401"
PROJECT = "P-SARSFIELD"


def _qualities(document: str, drawing_id: str = STRUCTURE_DRAWING):
    pages = sarsfield_documents()[document]
    return quality_for_reconstruction(
        SimpleNamespace(drawing_id=drawing_id, project_id=PROJECT,
                        accumulated=SimpleNamespace(pages=pages)),
        project_id=PROJECT,
    )


def _intake(document: str, drawing_id: str = STRUCTURE_DRAWING):
    pages = sarsfield_documents()[document]
    return intake_page_extractions(pages, project_id=PROJECT, source_drawing_id=drawing_id,
                                   known_member_marks=())


def _by_reference(intake):
    return {c.package.extraction.detail_reference: c for c in intake.collection.candidates}


# ======================================================================================
# 1-4, 8 — the computation, its keying and its scope.
# ======================================================================================
class TestTheMappingIsComputedAndScoped:
    def test_a_registered_fixture_blocks_the_exact_addressed_connection(self):
        intake = _intake("structure")
        mapping = source_disagreements_by_package(intake.collection.candidates, _qualities("structure"))
        by_reference = _by_reference(intake)
        assert "29/S102" in by_reference, "the fixture must carry the detail the audit names"
        package_id = by_reference["29/S102"].review_package_id
        assert mapping[package_id] == ((eq.FIELD_BOLT_SIZES, eq.DISAGREES),)

    def test_a_different_connection_on_the_same_drawing_is_unaffected(self):
        intake = _intake("structure")
        mapping = source_disagreements_by_package(intake.collection.candidates, _qualities("structure"))
        by_reference = _by_reference(intake)
        # 21/S101 AGREES — same drawing, same page, no disagreement.
        agreed = by_reference["21/S101"].review_package_id
        assert agreed not in mapping

    def test_a_different_drawing_is_unaffected(self):
        """The FABS reading has its OWN registered expectations, none of which is a DISAGREES."""
        intake = _intake("fabs", drawing_id="D-SARSFIELD-FABS")
        mapping = source_disagreements_by_package(intake.collection.candidates,
                                                  _qualities("fabs", "D-SARSFIELD-FABS"))
        assert mapping == {}

    def test_an_unregistered_reading_is_not_evaluated_and_blocks_nothing(self):
        alien = [{"page_number": 1, "drawing_number": "ZZZ", "revision": "1",
                  "parse_failed": False, "raw_members": [], "raw_connections": []}]
        quality = quality_for_reconstruction(
            SimpleNamespace(drawing_id="D-ZZZ", project_id=PROJECT,
                            accumulated=SimpleNamespace(pages=alien)), project_id=PROJECT)
        assert quality["D-ZZZ"].evaluated is False
        intake = _intake("structure")
        mapping = source_disagreements_by_package(intake.collection.candidates, quality)
        assert mapping == {}

    def test_only_disagrees_is_ever_carried(self):
        """31/S102's grade is UNRESOLVED and 28/S101's plate DISAGREES: only the latter appears,
        and `NOT_IN_CAPTURE` (a gap, e.g. 041's bolt group) never appears either."""
        intake = _intake("structure")
        mapping = source_disagreements_by_package(intake.collection.candidates, _qualities("structure"))
        by_reference = _by_reference(intake)
        assert mapping[by_reference["28/S101"].review_package_id] == \
            ((eq.FIELD_PLATE_THICKNESS, eq.DISAGREES),)
        assert by_reference["31/S102"].review_package_id not in mapping      # UNRESOLVED
        fabs = _intake("fabs", drawing_id="D-SARSFIELD-FABS")
        assert source_disagreements_by_package(fabs.collection.candidates,
                                               _qualities("fabs", "D-SARSFIELD-FABS")) == {}

    def test_a_lookup_miss_is_not_a_disagreement(self):
        intake = _intake("structure")
        # An EMPTY quality mapping: nothing was compared, so nothing is contradicted.
        mapping = source_disagreements_by_package(intake.collection.candidates, {})
        assert mapping == {}

    def test_the_default_is_empty_for_a_project_with_no_expectations(self):
        intake, _, _ = _workflow_built()
        qualities = quality_for_reconstruction(
            SimpleNamespace(drawing_id="D-ARKLES", project_id="P-ARKLES",
                            accumulated=SimpleNamespace(pages=[])), project_id="P-ARKLES")
        assert source_disagreements_by_package(intake.collection.candidates, qualities) == {}


# ======================================================================================
# 5-7 — computed at the reconstruction, carried through the resume.
# ======================================================================================
class TestTheMappingIsCarried:
    def test_the_reconstruction_carries_it_and_the_resume_preserves_it(self, monkeypatch):
        """The computation point is the reconstruction (its accumulated pages), and the mapping
        travels to the resumed representation the way `capture_run_ids` does. The mapping is
        INJECTED here so the carry is exercised on a real resume path without inventing a
        production expectation set."""
        from app.production_review import project_workflow_reconstruction as reconstruction_module
        from app.production_review import project_workflow_resumption as resumption
        from tests.test_real_world_j24a_revision_zero_producer import (
            ARKLES_PROJECT,
            _arkles_store,
            _reconstruct,
            _StubMatcher,
        )

        store = _arkles_store()
        base = _reconstruct(store, ARKLES_PROJECT)
        package_id = base.workflow.connections[0].package_id
        injected = {package_id: ((eq.FIELD_BOLT_SIZES, eq.DISAGREES),)}

        monkeypatch.setattr(
            reconstruction_module, "source_disagreements_by_package",
            lambda candidates, qualities: dict(injected))

        reconstruction = _reconstruct(store, ARKLES_PROJECT)
        assert reconstruction.source_disagreements_by_package_id == injected

        # …and the mapping reached site A/B: the named connection is REVIEW with the blocker.
        state = next(c for c in reconstruction.workflow.connections if c.package_id == package_id)
        assert state.decision == AUTOMATION_DECISION_REVIEW
        assert AUTOMATION_BLOCKER_SOURCE_DISAGREEMENT in set(state.blockers)

        resumed = resumption.resume_project_workflow(
            ARKLES_PROJECT, section_matcher=_StubMatcher(), repository=store, history=())
        assert resumed is not None
        assert resumed.source_disagreements_by_package_id == injected

    def test_an_unregistered_project_carries_an_empty_mapping(self):
        from tests.test_real_world_j24a_revision_zero_producer import (
            ARKLES_PROJECT, _arkles_store, _reconstruct,
        )

        reconstruction = _reconstruct(_arkles_store(), ARKLES_PROJECT)
        assert reconstruction.source_disagreements_by_package_id == {}


# ======================================================================================
# 9 — the address guard.
# ======================================================================================
class TestTheAddressGuard:
    def test_the_address_changes_with_the_reference_and_the_page(self):
        def _extraction(*, page=12, reference="29/S102", drawing="D"):
            return SimpleNamespace(source_drawing_id=drawing, source_page=page,
                                   detail_reference=reference)

        assert extraction_address(_extraction()) == ("D", 12, "29/S102")
        assert extraction_address(_extraction(reference="30/S102")) != extraction_address(_extraction())
        assert extraction_address(_extraction(page=13)) != extraction_address(_extraction())
        assert extraction_address(_extraction(drawing="OTHER")) != extraction_address(_extraction())
        # A non-string reference is reduced consistently, so the SAME one always compares equal.
        assert extraction_address(_extraction(reference={"a": 1})) == \
            extraction_address(_extraction(reference={"a": 1}))

    def test_the_rebuild_preserves_the_address(self):
        intake, _, built = _workflow_built()
        group = built.connection_tasks[0]
        candidate = next(c for c in intake.collection.candidates
                         if c.review_package_id == group.review_package_id)
        outcome = resolution_rerun.rerun_connection_after_resolutions(
            group, candidate.package,
            member_rows=HUMAN_SUPPLIED_MEMBER_ROWS,
            member_placements=HUMAN_SUPPLIED_MEMBER_PLACEMENTS,
            section_matcher=HUMAN_SUPPLIED_SECTION_MATCHER,
        )
        assert outcome.rebuilt_package.extraction is candidate.package.extraction
        assert extraction_address(outcome.rebuilt_package.extraction) == \
            extraction_address(candidate.package.extraction)

    def test_a_changed_address_fails_closed_rather_than_inheriting(self, monkeypatch):
        """A rebuild that produced a DIFFERENT address must not carry the old disagreement."""
        intake, _, built = _workflow_built()
        group = built.connection_tasks[0]
        candidate = next(c for c in intake.collection.candidates
                         if c.review_package_id == group.review_package_id)

        real_create = resolution_rerun.create_review_package

        def moved_create(extraction, supplement, **kwargs):
            moved = dataclasses.replace(extraction, detail_reference="MOVED-ELSEWHERE")
            return real_create(moved, supplement, **kwargs)

        monkeypatch.setattr(resolution_rerun, "create_review_package", moved_create)
        outcome = resolution_rerun.rerun_connection_after_resolutions(
            group, candidate.package,
            member_rows=HUMAN_SUPPLIED_MEMBER_ROWS,
            member_placements=HUMAN_SUPPLIED_MEMBER_PLACEMENTS,
            section_matcher=HUMAN_SUPPLIED_SECTION_MATCHER,
            source_disagreements=((eq.FIELD_BOLT_SIZES, eq.DISAGREES),),
        )
        assert extraction_address(outcome.rebuilt_package.extraction) != \
            extraction_address(candidate.package.extraction)
        assert AUTOMATION_BLOCKER_SOURCE_DISAGREEMENT not in set(outcome.blockers)


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(pytest.main([__file__, "-q"]))
