"""EVIDENCE-QUALITY TRUST BOUNDARY — a captured value is qualified by what the DRAWING states.

WHAT THIS PROVES
================
A vision reading is an OBSERVATION. Whether the drawing supports it is a separate, recorded
comparison (`app.validation.evidence_quality`) against source expectations bound to that reading's
own CONTENT IDENTITY. This file proves the boundary holds for the Sarsfield S401 reading:

  * a value the drawing CONTRADICTS is reported DISAGREES and is never presented as verified;
  * a source-stated value the capture never recorded is NOT_IN_CAPTURE, never agreement;
  * a value nobody has compared is NOT_EVALUATED — a missing value is NEVER AGREES;
  * a disagreement BLOCKS an automated output (the gate's new blocker), distinctly from the
    existing human-provenance rule — approval does not make a contradicted value correct;
  * the report does not print a contradicted value as an unqualified fact;
  * the expectations are bound to the reading's content, so they cannot leak to another document;
  * existing valid workflows are unchanged when no comparison has been recorded.

WHAT A PASSING TEST DOES NOT PROVE
==================================
Nothing here says the engineering is correct. AGREES means ONE recorded comparison matched; it is
not approval, adequacy or fabrication readiness. NOT_EVALUATED means nobody has compared this
reading at all — the ordinary state for every drawing whose values no human has recorded.

READ-ONLY: no capture, source PDF, production data, credential or permission is touched, and
nothing is staged or committed.
"""
from __future__ import annotations

import os
from pathlib import Path

os.environ.setdefault("SUPABASE_URL", "https://evidence-quality.test.supabase.co")
os.environ.setdefault("SUPABASE_SERVICE_ROLE_KEY", "evidence-quality-placeholder-not-a-credential")

import pytest  # noqa: E402

from app.accuracy.sarsfield_set import sarsfield_documents  # noqa: E402
from app.cad_engine.assembly_membership import (  # noqa: E402
    ASSEMBLY_MEMBERSHIP_UNRESOLVED,
    MEMBERSHIP_NO_ASSEMBLY_REFERENCE,
    assembly_membership,
)
from app.cad_engine.automation_gate import (  # noqa: E402
    AUTOMATION_BLOCKER_SOURCE_DISAGREEMENT,
    AUTOMATION_DECISION_REVIEW,
    evaluate_automation_gate,
)
from app.cad_engine.connection_review_package import (  # noqa: E402
    ai_connection_to_extraction,
    create_review_package,
)
from app.validation import evidence_quality as eq  # noqa: E402
from app.validation import source_expectation_registry as registry  # noqa: E402

S401_PAGE = 12
STRUCTURE = "structure"


def _structure_quality():
    return registry.evidence_quality_for(sarsfield_documents()[STRUCTURE])


def _reviewed_package(detail_reference="29/S102", page=S401_PAGE):
    extraction = ai_connection_to_extraction({
        "connects_members": [],
        "connection_type": "bolted rafter connection",
        "detail_reference": detail_reference,
        "page_num": page,
        "bolts": [{"quantity": 2, "size": "M16", "grade": "8.8"}],
    })
    return create_review_package(extraction, None, ())


# ======================================================================================
# The vocabulary — four scorecard outcomes plus the honest fifth.
# ======================================================================================
class TestTheVocabulary:
    def test_the_four_comparison_outcomes_are_the_scorecard_s_own(self):
        from app.accuracy import scorecard

        assert eq.AGREES is scorecard.AGREES
        assert eq.DISAGREES is scorecard.DISAGREES
        assert eq.UNRESOLVED is scorecard.UNRESOLVED
        assert eq.NOT_IN_CAPTURE is scorecard.NOT_IN_CAPTURE

    def test_not_evaluated_is_the_fifth_state_and_is_not_agreement(self):
        assert eq.NOT_EVALUATED not in (eq.AGREES, eq.DISAGREES, eq.UNRESOLVED, eq.NOT_IN_CAPTURE)
        assert eq.NOT_EVALUATED in eq.EVIDENCE_STATUSES
        assert eq.unverified(eq.NOT_EVALUATED) is True
        assert eq.unverified(eq.AGREES) is False

    def test_a_value_nobody_compared_is_never_agreement(self):
        """The requirement, stated as a property: only AGREES is a match."""
        for status in eq.EVIDENCE_STATUSES:
            assert (status == eq.AGREES) is (not eq.unverified(status))


# ======================================================================================
# 1 / 2 / 3 / 4 / 5 — the six recorded defects, each qualified by the drawing.
# ======================================================================================
class TestTheRecordedDefectsAreQualified:
    def test_detail_30_s102_mis_association_cannot_be_shown_as_verified(self):
        quality = _structure_quality()
        status = quality.status_of(S401_PAGE, "30/S102", eq.FIELD_CONNECTION_CONTENT)
        assert status == eq.DISAGREES
        assert eq.unverified(status) is True
        assert eq.qualification(status) == "SOURCE DISAGREES"

    def test_detail_29_m16_and_detail_33_m13_are_qualified_and_block(self):
        quality = _structure_quality()
        for reference in ("29/S102", "33/S102"):
            status = quality.status_of(S401_PAGE, reference, eq.FIELD_BOLT_SIZES)
            assert status == eq.DISAGREES, reference
            assert eq.blocks_automation(status) is True, reference
            assert eq.qualification(status) == "SOURCE DISAGREES"

    def test_detail_28_plate_thickness_is_not_an_ordinary_verified_specification(self):
        quality = _structure_quality()
        status = quality.status_of(S401_PAGE, "28/S101", eq.FIELD_PLATE_THICKNESS)
        assert status == eq.DISAGREES
        assert eq.unverified(status) is True and eq.qualification(status) == "SOURCE DISAGREES"
        # A required evidence field, so a mere gap would block too.
        assert eq.FIELD_PLATE_THICKNESS in eq.REQUIRED_EVIDENCE_FIELDS
        assert eq.blocks_automation(eq.NOT_IN_CAPTURE, required=True) is True

    def test_detail_31_bolt_grade_is_not_presented_as_source_stated(self):
        quality = _structure_quality()
        status = quality.status_of(S401_PAGE, "31/S102", eq.FIELD_BOLT_GRADE)
        assert status == eq.UNRESOLVED, "the sheet prints a size and no grade"
        assert status != eq.AGREES
        assert eq.qualification(status) == "SOURCE DOES NOT FIX"

    def test_mark_041_missing_bolt_group_is_not_confirmed_absence(self):
        quality = registry.evidence_quality_for(sarsfield_documents()["fabs"])
        status = quality.status_of(34, "041", eq.FIELD_BOLT_GROUP)
        assert status == eq.NOT_IN_CAPTURE
        assert status != eq.AGREES, "a gap must never be read as agreement"

    def test_the_report_does_not_print_a_contradicted_value_as_an_unqualified_fact(self):
        from app.report import pdf_generator

        quality = _structure_quality()
        bolts = pdf_generator._qualified("2× M16 Gr8.8", quality, S401_PAGE, "29/S102",
                                         eq.FIELD_BOLT_SIZES)
        plate = pdf_generator._qualified("13mm", quality, S401_PAGE, "28/S101",
                                         eq.FIELD_PLATE_THICKNESS)
        assert "[SOURCE DISAGREES]" in bolts
        assert "[SOURCE DISAGREES]" in plate

    def test_every_value_states_whether_it_was_compared_and_what_the_comparison_found(self):
        """Stage 4 changed this DELIBERATELY: AGREES and NOT_EVALUATED are labelled too.

        Leaving them bare made an uncompared value read as a verified one — the impression the
        vocabulary exists to prevent — so every row now carries its status token, and the label's
        MEANING is printed once in the report legend (`qualification_text`)."""
        from app.report import pdf_generator

        quality = _structure_quality()
        assert pdf_generator._qualified("2× M20 Gr8.8", quality, S401_PAGE, "21/S101",
                                        eq.FIELD_BOLT_SIZES) == \
            f"2× M20 Gr8.8  [{eq.qualification(eq.AGREES)}]"          # AGREES
        assert pdf_generator._qualified("2× M20 Gr8.8", eq.NO_EVIDENCE, S401_PAGE, "21/S101",
                                        eq.FIELD_BOLT_SIZES) == \
            f"2× M20 Gr8.8  [{eq.qualification(eq.NOT_EVALUATED)}]"   # NOT_EVALUATED


# ======================================================================================
# 3 (enforcement) — an automated output is blocked by a recorded disagreement.
# ======================================================================================
class TestTheAutomationBoundary:
    def test_a_recorded_disagreement_blocks_automation(self):
        quality = _structure_quality()
        findings = eq.blocking_findings_for(quality, _reviewed_package().extraction)
        assert (eq.FIELD_BOLT_SIZES, eq.DISAGREES) in findings

        result = evaluate_automation_gate(_reviewed_package(), validation_passed=True,
                                          source_disagreements=findings)
        assert result.decision == AUTOMATION_DECISION_REVIEW
        codes = {finding.code for finding in result.blockers}
        assert AUTOMATION_BLOCKER_SOURCE_DISAGREEMENT in codes

    def test_without_a_comparison_the_gate_is_unchanged(self):
        """The ordinary state — nobody recorded what this drawing states — changes nothing."""
        package = _reviewed_package()
        assert evaluate_automation_gate(package) == evaluate_automation_gate(
            package, source_disagreements=())

    def test_a_gap_on_an_unrequired_field_does_not_block(self):
        """A missing bolt group is reported, not silently confirmed — but bolts are not a field
        the EXISTING contract requires, so its absence alone does not block."""
        assert eq.blocks_automation(eq.NOT_IN_CAPTURE, required=False) is False
        assert eq.blocks_automation(eq.NOT_IN_CAPTURE, required=True) is True
        assert eq.blocks_automation(eq.UNRESOLVED) is False
        assert eq.blocks_automation(eq.NOT_EVALUATED) is False
        assert eq.blocks_automation(eq.AGREES) is False

    def test_an_agreement_never_becomes_a_blocker(self):
        quality = _structure_quality()
        assert quality.status_of(S401_PAGE, "21/S101", eq.FIELD_BOLT_SIZES) == eq.AGREES
        assert eq.blocking_findings(quality, S401_PAGE, "21/S101") == ()


# ======================================================================================
# 6 — bound to the reading's content, and cannot leak to another document.
# ======================================================================================
class TestTheIdentityBinding:
    def test_a_different_reading_is_not_evaluated_rather_than_mismatched(self):
        alien = [{"page_number": 1, "drawing_number": "ZZZ", "revision": "1",
                  "parse_failed": False, "raw_members": [], "raw_connections": []}]
        quality = registry.evidence_quality_for(alien)
        assert quality.evaluated is False
        assert quality.status_of(1, "anything", eq.FIELD_BOLT_SIZES) == eq.NOT_EVALUATED

    def test_sarsfield_expectations_do_not_reach_another_document(self):
        """The S401 expectations match the S401 reading only; the FABS reading gets its OWN set."""
        documents = sarsfield_documents()
        structure = registry.evidence_quality_for(documents["structure"])
        fabs = registry.evidence_quality_for(documents["fabs"])
        assert structure.status_of(S401_PAGE, "29/S102", eq.FIELD_BOLT_SIZES) == eq.DISAGREES
        assert fabs.status_of(S401_PAGE, "29/S102", eq.FIELD_BOLT_SIZES) == eq.NOT_EVALUATED

    def test_the_identity_is_content_and_not_a_name(self):
        documents = sarsfield_documents()
        renamed = [dict(page, drawing_number="RENAMED") for page in documents[STRUCTURE]]
        assert eq.reading_identity(renamed) != eq.reading_identity(documents[STRUCTURE])
        assert registry.evidence_quality_for(renamed).evaluated is False

    def test_a_set_scoped_to_a_project_matches_only_inside_it(self):
        documents = sarsfield_documents()
        sets = (eq.SourceExpectationSet(
            identity=eq.reading_identity(documents[STRUCTURE]),
            expectations=(),
            project_id="P-1",
        ),)
        assert eq.resolve_set(documents[STRUCTURE], sets, project_id="P-1") is not None
        assert eq.resolve_set(documents[STRUCTURE], sets, project_id="P-2") is None


# ======================================================================================
# Stage 0 — a SCOPED set admits only the caller that names that exact project.
# ======================================================================================
def _scoped(project_id):
    return (eq.SourceExpectationSet(
        identity=eq.reading_identity(sarsfield_documents()[STRUCTURE]),
        expectations=(),
        project_id=project_id,
    ),)


def _unscoped():
    return (eq.SourceExpectationSet(
        identity=eq.reading_identity(sarsfield_documents()[STRUCTURE]),
        expectations=(),
    ),)


class TestProjectScopingIsFailClosed:
    def test_a_scoped_set_matches_the_exact_project(self):
        sets = _scoped("P-1")
        assert eq.resolve_set(sarsfield_documents()[STRUCTURE], sets, project_id="P-1") is sets[0]

    def test_a_scoped_set_never_matches_an_unscoped_caller(self):
        """The hole Stage 0 closes: a caller that names NO project cannot be given a project's
        expectations, however well the content matches."""
        pages = sarsfield_documents()[STRUCTURE]
        assert eq.resolve_set(pages, _scoped("P-1")) is None
        assert eq.resolve_set(pages, _scoped("P-1"), project_id=None) is None

    def test_a_scoped_set_never_matches_a_different_project(self):
        pages = sarsfield_documents()[STRUCTURE]
        assert eq.resolve_set(pages, _scoped("P-1"), project_id="P-2") is None
        assert eq.resolve_set(pages, _scoped("P-1"), project_id="P-1 ") is None   # exact, not trimmed

    def test_an_unscoped_set_is_unchanged_and_matches_any_caller(self):
        pages = sarsfield_documents()[STRUCTURE]
        sets = _unscoped()
        assert eq.resolve_set(pages, sets) is sets[0]
        assert eq.resolve_set(pages, sets, project_id="P-1") is sets[0]
        assert eq.resolve_set(pages, sets, project_id="P-2") is sets[0]

    def test_a_miss_is_fail_closed_and_never_agreement(self):
        """A scoped set the caller cannot claim yields NOT_EVALUATED for every field."""
        pages = sarsfield_documents()[STRUCTURE]
        quality = eq.assess(pages, _scoped("P-1"), project_id="P-2")
        assert quality.evaluated is False
        for reference in ("29/S102", "30/S102"):
            status = quality.status_of(S401_PAGE, reference, eq.FIELD_BOLT_SIZES)
            assert status == eq.NOT_EVALUATED
            assert status != eq.AGREES
        # and the same reading against its OWN project still resolves
        assert eq.assess(pages, _scoped("P-1"), project_id="P-1").evaluated is True


# ======================================================================================
# 7 / 8 — existing workflows and the membership safeguard are untouched.
# ======================================================================================
class TestNothingExistingMoved:
    def test_the_gate_module_still_imports_only_its_fenced_layers(self):
        import ast

        import app.cad_engine.automation_gate as gate

        tree = ast.parse(Path(gate.__file__).read_text())
        imported = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                imported.update(alias.name for alias in node.names)
            elif isinstance(node, ast.ImportFrom):
                imported.add(node.module)
        assert imported == {
            "collections.abc", "dataclasses",
            "app.cad_engine.connection_review_package",
            "app.cad_engine.project_connection_review",
            "app.cad_engine.reviewed_connection_specification",
        }

    def test_marks_041_and_043_stay_unresolved_for_a006(self):
        pages = sarsfield_documents()["fabs"]
        for mark in ("041", "043"):
            result = assembly_membership(mark, "A006", pages)
            assert result.state == ASSEMBLY_MEMBERSHIP_UNRESOLVED
            assert result.reason == MEMBERSHIP_NO_ASSEMBLY_REFERENCE


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(pytest.main([__file__, "-q"]))
