"""A006 ONE-WAY COMPARISON HARNESS.

WHAT THIS PROVES
================
Comparison consumes a frozen design-source generation result and reports matches,
mismatches, missing evidence and comparison-source conflicts. It cannot run before generation,
cannot accept a design source as comparison evidence, cannot accept an unregistered or
identity-mismatched document, and cannot change the generation result. The generation module
does not import the comparison module: the arrow points one way.

The synthetic design pages are labelled SYNTHETIC; no A006 fact is invented for production.
"""
from __future__ import annotations

import dataclasses
import inspect
import json
import os
from pathlib import Path

os.environ.setdefault("SUPABASE_URL", "https://a006-comparison.test.supabase.co")
os.environ.setdefault(
    "SUPABASE_SERVICE_ROLE_KEY", "a006-comparison-placeholder-not-a-credential")

import pytest  # noqa: E402

import app.cad_engine.a006_comparison as comparison_module  # noqa: E402
import app.cad_engine.a006_design_generation as generation_module  # noqa: E402
from app.cad_engine.a006_comparison import (  # noqa: E402
    COMPARISON_MATCH,
    COMPARISON_MISMATCH,
    COMPARISON_MISSING_EVIDENCE,
    COMPARISON_NOT_IN_COMPARISON,
    COMPARISON_SOURCE_CONFLICTED,
    COMPARISON_STATUS_INCOMPLETE,
    COMPARISON_STATUS_MATCH,
    COMPARISON_STATUS_NO_EVIDENCE,
    COMPARISON_STATUS_MISMATCH,
    ComparisonEvidence,
    ComparisonFact,
    ComparisonSource,
    comparison_evidence_for_project,
    compare_a006_generation,
    run_a006_comparison,
)
from app.cad_engine.a006_design_generation import (  # noqa: E402
    design_source_schedule_for_project,
    generation_fingerprint,
)
from app.cad_engine.a006_source_registry import (  # noqa: E402
    A1_ARCHITECTURAL_SOURCE_ID,
    ASSEMBLY_COMPARISON_SOURCE_ID,
    DEFAULT_SOURCE_REGISTRY,
    FABRICATION_COMPARISON_SOURCE_ID,
    PURPOSE_COMPARISON,
    ObservedSource,
    SOURCE_REFUSED_IDENTITY_MISMATCH,
    SOURCE_REFUSED_PAGE_COUNT_MISMATCH,
    SOURCE_REFUSED_ROLE_PROHIBITED,
    SOURCE_REFUSED_UNREGISTERED,
    SourceRoleRefused,
    classify_source,
)
from app.cad_engine.assembly_schedule import AssemblySchedule  # noqa: E402
from tests.test_real_world_a006_source_role_gate import (  # noqa: E402
    A1,
    ASSEMBLY,
    ASSY,
    FABS,
    PROJECT,
    _design_store,
    build_store,
    real_pages,
    synthetic_member,
    synthetic_page,
)

REG = DEFAULT_SOURCE_REGISTRY


def _generate(store):
    return design_source_schedule_for_project(PROJECT, ASSEMBLY, repository=store)


def _source(registered, facts):
    return ComparisonSource(
        source_id=registered.source_id,
        file_name=registered.file_name,
        role=registered.role,
        content_sha256=registered.content_sha256,
        page_count=registered.page_count,
        facts=tuple(facts),
    )


def _fact(mark, section, length_mm, quantity, citation="SYNTHETIC page 1"):
    return ComparisonFact(
        mark=mark, section=section, length_mm=length_mm, quantity=quantity,
        assembly_reference=ASSEMBLY, citation=citation,
    )


# ======================================================================================
# 1. The report: matches, mismatches, missing evidence, and not-in-comparison.
# ======================================================================================
def test_a_match_is_reported_as_a_match_and_not_as_verification():
    generation = _generate(_design_store(conflict=False))
    evidence = ComparisonEvidence(sources=(
        _source(ASSY, [_fact("M1", "100x10FL", 100, 1)]),
    ))
    report = compare_a006_generation(generation, evidence)

    assert report.status == COMPARISON_STATUS_MATCH
    assert len(report.matches) == 3  # section, length, quantity
    assert report.mismatches == ()
    assert report.comparison_is_verification is False
    assert report.fabrication_readiness == "NOT_READY"
    assert "not verification" in report.matches[0].statement


def test_a_value_disagreement_is_a_mismatch_and_is_not_resolved():
    generation = _generate(_design_store(conflict=False))
    # The comparison sources AGREE with each other (110x10FL) and differ from generation.
    evidence = ComparisonEvidence(sources=(
        _source(ASSY, [_fact("M1", "110x10FL", 100, 1)]),
        _source(FABS, [_fact("M1", "110x10FL", 100, 1)]),
    ))
    report = compare_a006_generation(generation, evidence)

    assert report.status == COMPARISON_STATUS_MISMATCH
    mismatches = report.mismatches
    assert mismatches
    assert {outcome.field for outcome in mismatches} == {"section"}
    assert mismatches[0].generation_value == "100x10FL"
    assert mismatches[0].comparison_values == ("110x10FL",)
    assert mismatches[0].sources == tuple(sorted((ASSY.source_id, FABS.source_id)))
    assert "Neither value is replaced or approved" in mismatches[0].statement


def test_comparison_sources_disagreeing_with_each_other_are_source_conflicted():
    generation = _generate(_design_store(conflict=False))
    evidence = ComparisonEvidence(sources=(
        _source(ASSY, [_fact("M1", "100x10FL", 100, 1)]),
        _source(FABS, [_fact("M1", "110x10FL", 100, 1)]),
    ))
    report = compare_a006_generation(generation, evidence)
    conflicted = report.of(COMPARISON_SOURCE_CONFLICTED)
    assert conflicted
    assert conflicted[0].field == "section"
    assert set(conflicted[0].comparison_values) == {"100x10FL", "110x10FL"}


def test_a_comparison_mark_absent_from_generation_is_missing_evidence_never_promoted():
    generation = _generate(_design_store(conflict=False))
    evidence = ComparisonEvidence(sources=(
        _source(ASSY, [
            _fact("M1", "100x10FL", 100, 1),
            _fact("C1", "80x8FL", 50, 2),
        ]),
    ))
    report = compare_a006_generation(generation, evidence)

    missing = report.missing_evidence
    assert [outcome.mark for outcome in missing] == ["C1"]
    assert missing[0].generation_value is None
    assert "NOT promoted into generation" in missing[0].statement
    # The generation result still has no C1 row.
    assert generation.schedule.marks == ("M1",)
    assert report.status == COMPARISON_STATUS_INCOMPLETE


def test_a_generation_mark_absent_from_comparison_is_not_in_comparison():
    store = build_store([
        {"source": A1, "document_id": "doc-a1", "drawing_id": "drawing-a1",
         "pages": [synthetic_page(
             1,
             [synthetic_member("M1", "100x10FL", 100, 1),
              synthetic_member("G1", "200x10FL", 200, 1)],
             drawing_number="SYNTHETIC-A1.01")]},
    ])
    generation = _generate(store)
    evidence = ComparisonEvidence(sources=(
        _source(ASSY, [_fact("M1", "100x10FL", 100, 1)]),
    ))
    report = compare_a006_generation(generation, evidence)
    not_compared = report.of(COMPARISON_NOT_IN_COMPARISON)
    assert [outcome.mark for outcome in not_compared] == ["G1"]
    assert report.status == COMPARISON_STATUS_INCOMPLETE


def test_a_missing_mark_with_contradictory_comparison_sources_reports_both_findings():
    generation = _generate(_design_store(conflict=False))
    evidence = ComparisonEvidence(sources=(
        _source(ASSY, [_fact("C1", "80x8FL", 50, 2)]),
        _source(FABS, [_fact("C1", "90x8FL", 50, 2)]),
    ))
    report = compare_a006_generation(generation, evidence)
    assert [outcome.mark for outcome in report.missing_evidence] == ["C1"]
    conflicted = [outcome for outcome in report.of(COMPARISON_SOURCE_CONFLICTED)
                  if outcome.mark == "C1"]
    assert conflicted
    assert conflicted[0].field == "section"


# ======================================================================================
# 2. The arrow is one-way: no generation input, no mutation, no import back.
# ======================================================================================
def test_two_blanks_are_no_evidence_not_a_match():
    # A project whose only recorded document is a comparison source generates nothing.
    store = build_store([
        {"source": ASSY, "document_id": "doc-assy", "drawing_id": "drawing-assy",
         "pages": [synthetic_page(1, [], drawing_number="SYNTHETIC-ASSY.01")]},
    ])
    empty_generation = _generate(store)
    report = compare_a006_generation(
        empty_generation, ComparisonEvidence(sources=()))
    assert report.status == COMPARISON_STATUS_NO_EVIDENCE
    assert report.outcomes == ()
    assert report.comparison_is_verification is False


def test_comparison_refuses_to_run_before_generation_has_produced_a_result():
    bare = AssemblySchedule(assembly_reference=ASSEMBLY, rows=(), state="EMPTY")
    evidence = ComparisonEvidence(sources=())
    with pytest.raises(TypeError, match="frozen DesignSourceGeneration"):
        compare_a006_generation(bare, evidence)  # type: ignore[arg-type]


def test_the_generation_result_is_frozen_and_unchanged_by_comparison():
    generation = _generate(_design_store(conflict=False))
    before = generation_fingerprint(generation)
    evidence = ComparisonEvidence(sources=(
        _source(ASSY, [_fact("M1", "100x10FL", 100, 1)]),
    ))
    report = compare_a006_generation(generation, evidence)

    assert report.generation_fingerprint == before
    assert report.generation_unchanged is True
    assert generation_fingerprint(generation) == before

    with pytest.raises(dataclasses.FrozenInstanceError):
        generation.fabrication_readiness = "READY"  # type: ignore[misc]
    with pytest.raises(dataclasses.FrozenInstanceError):
        generation.schedule.rows = ()  # type: ignore[misc]
    if generation.schedule.rows:
        with pytest.raises(dataclasses.FrozenInstanceError):
            generation.schedule.rows[0].section = "REPLACED"  # type: ignore[misc]


def test_the_generation_module_does_not_import_the_comparison_module():
    source = Path(inspect.getfile(generation_module)).read_text()
    assert "a006_comparison" not in source
    assert "compare_a006_generation" not in source


def test_no_application_module_other_than_comparison_imports_the_harness():
    import re

    root = Path(inspect.getfile(generation_module)).resolve().parents[2] / "app"
    import_line = re.compile(
        r"^\s*(?:from|import)\s+app\.cad_engine\.a006_comparison\b", re.MULTILINE)
    offenders = []
    for path in root.rglob("*.py"):
        if path.name == "a006_comparison.py":
            continue
        if import_line.search(path.read_text()):
            offenders.append(str(path))
    assert offenders == []


def test_generation_accepts_no_comparison_input():
    parameters = inspect.signature(design_source_schedule_for_project).parameters
    assert not [name for name in parameters if "comparison" in name.lower()]
    assert not [name for name in parameters if "evidence" in name.lower()]


# ======================================================================================
# 3. Who may be comparison evidence.
# ======================================================================================
def test_a_design_source_offered_as_comparison_evidence_is_refused():
    generation = _generate(_design_store(conflict=False))
    evidence = ComparisonEvidence(sources=(
        _source(A1, [_fact("M1", "100x10FL", 100, 1)]),
    ))
    with pytest.raises(SourceRoleRefused) as raised:
        compare_a006_generation(generation, evidence)
    assert raised.value.code == SOURCE_REFUSED_ROLE_PROHIBITED


def test_an_unregistered_comparison_source_is_refused():
    generation = _generate(_design_store(conflict=False))
    evidence = ComparisonEvidence(sources=(ComparisonSource(
        source_id="unknown",
        file_name="unknown.pdf",
        role="ASSEMBLY_COMPARISON",
        content_sha256="0" * 64,
        page_count=7,
        facts=(_fact("M1", "100x10FL", 100, 1),),
    ),))
    with pytest.raises(SourceRoleRefused) as raised:
        compare_a006_generation(generation, evidence)
    assert raised.value.code == SOURCE_REFUSED_UNREGISTERED


def test_a_comparison_source_with_a_substituted_hash_is_refused():
    generation = _generate(_design_store(conflict=False))
    evidence = ComparisonEvidence(sources=(ComparisonSource(
        source_id=ASSY.source_id,
        file_name=ASSY.file_name,
        role=ASSY.role,
        content_sha256=FABS.content_sha256,
        page_count=ASSY.page_count,
        facts=(_fact("M1", "100x10FL", 100, 1),),
    ),))
    with pytest.raises(SourceRoleRefused) as raised:
        compare_a006_generation(generation, evidence)
    assert raised.value.code == SOURCE_REFUSED_IDENTITY_MISMATCH


def test_a_comparison_source_with_the_wrong_page_count_is_refused():
    generation = _generate(_design_store(conflict=False))
    evidence = ComparisonEvidence(sources=(ComparisonSource(
        source_id=ASSY.source_id,
        file_name=ASSY.file_name,
        role=ASSY.role,
        content_sha256=ASSY.content_sha256,
        page_count=99,
        facts=(_fact("M1", "100x10FL", 100, 1),),
    ),))
    with pytest.raises(SourceRoleRefused) as raised:
        compare_a006_generation(generation, evidence)
    assert raised.value.code == SOURCE_REFUSED_PAGE_COUNT_MISMATCH


# ======================================================================================
# 4. The real captures: ASSY/FABS become comparison facts only.
# ======================================================================================
def test_real_assy_and_fabs_evidence_is_read_as_comparison_only():
    store = build_store([
        {"source": ASSY, "document_id": "doc-assy", "drawing_id": "drawing-assy",
         "pages": real_pages("sarsfield_assy_page_extractions.json")},
        {"source": FABS, "document_id": "doc-fabs", "drawing_id": "drawing-fabs",
         "pages": real_pages("sarsfield_fabs_page_extractions.json")},
    ])
    evidence = comparison_evidence_for_project(
        PROJECT, ASSEMBLY, repository=store)

    assert {source.source_id for source in evidence.sources} == {
        ASSEMBLY_COMPARISON_SOURCE_ID, FABRICATION_COMPARISON_SOURCE_ID}
    facts = [
        fact for source in evidence.sources for fact in source.facts
    ]
    fact_marks = {fact.mark for fact in facts}
    # Comparison keeps the CAPTURED spellings: FABS p44 prints `054x`, ASSY p6 prints
    # `054X`. No identity decision is applied here, and the two are not merged.
    assert fact_marks == {"054X", "054x", "055X", "CL006", "PL032", "PL052"}
    # FABS drawing 046 states PL032 under assembly "1", so it is not an A006 fact.
    assert all(fact.assembly_reference == ASSEMBLY for fact in facts)
    # ASSY p6 and FABS p44 state PL032's section differently; both are comparison facts.
    pl032_sections = {
        fact.section for fact in facts if fact.mark == "PL032"
    }
    assert pl032_sections == {"82x10FL", "82x10PL"}

    # The design generation over the same store remains EMPTY: comparison facts never leak.
    generation = _generate(store)
    assert generation.schedule.rows == ()
    report = compare_a006_generation(generation, evidence)
    assert report.status == COMPARISON_STATUS_INCOMPLETE
    assert {outcome.mark for outcome in report.missing_evidence} == fact_marks
    assert generation.schedule.rows == ()


def test_the_one_call_harness_reads_evidence_then_compares_without_a_back_edge():
    store = build_store([
        {"source": ASSY, "document_id": "doc-assy", "drawing_id": "drawing-assy",
         "pages": real_pages("sarsfield_assy_page_extractions.json")},
    ])
    generation = _generate(store)
    report = run_a006_comparison(
        PROJECT, ASSEMBLY, generation, repository=store)
    assert report.generation_authority == "DESIGN_SOURCE_GENERATION"
    assert report.status == COMPARISON_STATUS_INCOMPLETE
    assert report.missing_evidence
    assert report.generation_unchanged is True


def test_comparison_evidence_ignores_a_design_document_and_says_why():
    store = build_store([
        {"source": A1, "document_id": "doc-a1", "drawing_id": "drawing-a1",
         "pages": [synthetic_page(
             1, [synthetic_member("M1", "100x10FL", 100, 1)])]},
        {"source": ASSY, "document_id": "doc-assy", "drawing_id": "drawing-assy",
         "pages": real_pages("sarsfield_assy_page_extractions.json")},
    ])
    evidence = comparison_evidence_for_project(
        PROJECT, ASSEMBLY, repository=store)
    assert {source.source_id for source in evidence.sources} == {
        ASSEMBLY_COMPARISON_SOURCE_ID}
    assert [document.source_id for document in evidence.ignored] == [A1.source_id]
    assert evidence.ignored[0].code == SOURCE_REFUSED_ROLE_PROHIBITED
    assert "generation evidence, not comparison evidence" in (
        evidence.ignored[0].statement)


def test_comparison_evidence_ignores_an_unregistered_document():
    store = build_store([
        {"source": A1, "document_id": "doc-a1", "drawing_id": "drawing-a1",
         "document_overrides": {"content_sha256": "1" * 64},
         "pages": [synthetic_page(
             1, [synthetic_member("M1", "100x10FL", 100, 1)])]},
    ])
    evidence = comparison_evidence_for_project(
        PROJECT, ASSEMBLY, repository=store)
    assert evidence.sources == ()
    assert evidence.ignored[0].code == SOURCE_REFUSED_UNREGISTERED


def test_a_registered_fabrication_source_is_admitted_for_comparison():
    classification = classify_source(
        ObservedSource(content_sha256=FABS.content_sha256, page_count=FABS.page_count),
        purpose=PURPOSE_COMPARISON,
    )
    assert classification.comparison_permitted is True
    assert classification.generation_permitted is False
    assert classification.role == FABS.role
