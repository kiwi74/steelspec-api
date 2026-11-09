"""A006 STEEL MEMBER SCHEDULE READINESS — ELIGIBILITY AND EVIDENCE TESTS.

WHAT THIS PROVES
================
Only explicit steel sections with a source-backed steel member type enter the readiness
projection. Timber, concrete and masonry candidates are excluded, not assumed steel.
Citations survive, missing fields stay null, conflicting/ambiguous evidence is retained,
fabrication sources cannot enter, the output is deterministic and the frozen generation is
unchanged.
"""
from __future__ import annotations

import dataclasses
import json
import os
from pathlib import Path

os.environ.setdefault("SUPABASE_URL", "https://a006-steel-readiness.test.supabase.co")
os.environ.setdefault(
    "SUPABASE_SERVICE_ROLE_KEY", "a006-steel-readiness-placeholder-not-a-credential")

import pytest  # noqa: E402

from app.cad_engine.a006_design_generation import generation_fingerprint  # noqa: E402
from app.cad_engine.a006_design_member_register import (  # noqa: E402
    design_member_register_for_project,
)
from app.cad_engine.a006_design_schedule_candidate import (  # noqa: E402
    design_member_schedule_candidates,
)
from app.cad_engine.a006_design_schedule_enrichment import load_enrichment  # noqa: E402
from app.cad_engine.a006_member_location_evidence import (  # noqa: E402
    load_location_evidence,
)
from app.cad_engine.a006_design_schedule_candidate import (  # noqa: E402
    DesignMemberScheduleCandidate,
    DesignMemberScheduleCandidates,
)
from app.cad_engine.a006_design_schedule_enrichment import (  # noqa: E402
    EMPTY_ENRICHMENT,
)
from app.cad_engine.a006_member_location_evidence import (  # noqa: E402
    EMPTY_LOCATION_EVIDENCE,
)
from app.cad_engine.a006_steel_schedule_readiness import (  # noqa: E402
    FAMILY_COMPOSITE_MEMBER_PLATE,
    SECTION_COMPOSITE,
    SECTION_NON_STEEL,
    SECTION_STEEL,
    SECTION_UNCLASSIFIED,
    build_steel_schedule_readiness,
    classify_steel_section,
)
from app.cad_engine.a006_source_registry import (  # noqa: E402
    FABRICATION_COMPARISON_SOURCE_ID,
)
from tests.test_real_world_a006_design_source_extraction import (  # noqa: E402
    capture_available,
    design_store,
    generate,
)

REPO = Path(__file__).resolve().parents[1]
CAPTURE_DIR = REPO / "artifacts" / "a006-design-source-captures"


@pytest.fixture(scope="module")
def setup():
    if not capture_available():
        pytest.skip("the real design captures are not present")
    store = design_store()
    generation = generate()
    register = design_member_register_for_project(
        store.project_id, repository=store, generation=generation)
    enrichment = load_enrichment(
        CAPTURE_DIR / "a006-design-member-schedule-enrichment.json")
    location = load_location_evidence(
        CAPTURE_DIR / "a006-design-member-location-evidence.json")
    candidates = design_member_schedule_candidates(
        register, enrichment=enrichment, location_evidence=location)
    readiness = build_steel_schedule_readiness(candidates)
    return store, generation, register, candidates, readiness


def _row(readiness, mark):
    return next(row for row in readiness.rows if row.mark == mark)


# ======================================================================================
# 1. Section classification and eligibility.
# ======================================================================================
def test_section_classifier_recognises_explicit_families():
    for section, family in (
        ("250PFC", "PFC"),
        ("200PFC PORTAL LEGS", "PFC"),
        ("150UB18", "UB"),
        ("200UB30", "UB"),
        ("250UB31", "UB"),
        ("250UC73", "UC"),
        ("75x5 SHS", "SHS"),
        ("89x6 SHS", "SHS"),
        ("200x100x5 RHJ", "RHJ"),
    ):
        result = classify_steel_section(section)
        assert result.state == SECTION_STEEL, (section, result)
        assert result.family == family, (section, result)

    for section, family in (
        ("2/240x45 SG8", "TIMBER"),
        ("140x45 SG8 - 400 CRS", "TIMBER"),
        ("300W EDGE FOOTING", "CONCRETE"),
        ("1200x400x400D CONC PAD", "CONCRETE"),
        ("400Wx500D STRIP FOOTING", "CONCRETE"),
        ("200 BLOCK WALL, D12 - 600 E.W. CENTRAL", "MASONRY"),
        ("400x190 BLOCK LINTEL, 4 - D12 + R6 STPS - 200 CRS", "MASONRY"),
    ):
        result = classify_steel_section(section)
        assert result.state == SECTION_NON_STEEL, (section, result)
        assert result.family == family, (section, result)

    assert classify_steel_section("UNOBTAINIUM").state == SECTION_UNCLASSIFIED

    # A composite counted-member-plus-plate is not a steel member as a whole. The
    # plate evidence is retained in the matched token, but the category is unresolved.
    composite = classify_steel_section(
        "2/190x45 + 180x6 PL, M12 BOLTS STAGGERED - 600 CRS")
    assert composite.state == SECTION_COMPOSITE
    assert composite.family == FAMILY_COMPOSITE_MEMBER_PLATE
    assert composite.matched_token == "2/190x45 + 180x6 PL"
    assert composite.is_steel is None
    assert "schedule category is unresolved" in composite.basis

    # A plain plate is still an explicit steel plate designation.
    plate = classify_steel_section("180x6 PL")
    assert plate.state == SECTION_STEEL
    assert plate.family == "PLATE_OR_FLAT_BAR"

    # An explicit timber token wins over the plate token in the same section.
    timber_plate = classify_steel_section("2/190x45 SG8 + 180x6 PL")
    assert timber_plate.state == SECTION_NON_STEEL
    assert timber_plate.family == "TIMBER"


def test_only_steel_candidates_enter_and_the_count_is_runtime(setup):
    _, _, _, candidates, readiness = setup
    assert readiness.candidate_row_count == len(candidates.rows)
    expected = {
        candidate.mark for candidate in candidates.rows
        if classify_steel_section(candidate.section).state == SECTION_STEEL
        and candidate.member_type in {"beam", "column", "joist"}
        and "member_type" not in candidate.conflicting_evidence
    }
    assert {row.mark for row in readiness.rows} == expected
    assert len(readiness.rows) == len(expected)
    # Actual Sarsfield result: eleven readiness rows out of thirty-four candidates.
    assert len(readiness.rows) == 11
    assert {row.mark for row in readiness.rows} == {
        "B12", "B14", "B15", "B16", "B2", "B5", "B6", "B7", "B8", "C1", "C2"}


def test_non_steel_candidates_are_excluded_with_a_reason(setup):
    _, _, _, _, readiness = setup
    excluded = {row.mark: row for row in readiness.excluded}
    assert set(excluded) == {
        "B1", "B3", "B4", "B9", "B10", "B11", "B13", "C3", "CJ1",
        "F1", "F2", "F3", "F4", "F5", "FS1", "J1", "J2", "J3",
        "P1", "R1", "R2", "W1", "W2"}
    assert {excluded[mark].section_family
            for mark in ("B3", "B4", "B9", "B10", "B11", "C3", "CJ1",
                         "FS1", "J1", "J2", "J3", "R1", "R2")} == {"TIMBER"}
    assert {excluded[mark].section_family
            for mark in ("F1", "F2", "F3", "F4", "F5")} == {"CONCRETE"}
    assert {excluded[mark].section_family
            for mark in ("W1", "W2", "B13")} == {"MASONRY"}
    assert excluded["P1"].section_state == SECTION_UNCLASSIFIED
    assert excluded["B1"].section_state == SECTION_COMPOSITE
    assert excluded["B1"].section_family == FAMILY_COMPOSITE_MEMBER_PLATE
    assert "schedule category is unresolved" in excluded["B1"].reason
    assert all("not a steel member candidate" in row.reason
               for row in readiness.excluded)


def test_steel_section_with_unresolved_member_type_is_excluded(setup):
    _, _, _, candidates, _ = setup
    b16 = next(row for row in candidates.rows if row.mark == "B16")
    unresolved = dataclasses.replace(b16, member_type=None)
    synthetic = dataclasses.replace(candidates, rows=(unresolved,))
    readiness = build_steel_schedule_readiness(synthetic)
    assert readiness.rows == ()
    assert readiness.excluded[0].mark == "B16"
    assert "member type is unresolved" in readiness.excluded[0].reason

    unclassified = dataclasses.replace(b16, section="UNOBTAINIUM")
    synthetic = dataclasses.replace(candidates, rows=(unclassified,))
    readiness = build_steel_schedule_readiness(synthetic)
    assert readiness.rows == ()
    assert readiness.excluded[0].section_state == SECTION_UNCLASSIFIED


# ======================================================================================
# 2. Provenance and strongest supported fields.
# ======================================================================================
def test_citations_and_source_provenance_survive(setup):
    _, _, _, candidates, readiness = setup
    by_mark = {row.mark: row for row in candidates.rows}
    for row in readiness.rows:
        candidate = by_mark[row.mark]
        assert set(candidate.citations) <= set(row.citations)
        assert [source["citation"] for source in row.sources] == list(
            candidate.citations)
        assert {source.source_id for source in candidate.sources} <= set(
            row.source_ids)

    b16 = _row(readiness, "B16")
    assert b16.detail_reference == "38/S101"
    assert b16.connection_references == ("38/S101",)
    assert "S401 page 12 rev E" in " ".join(b16.citations)
    assert b16.sources

    b8 = _row(readiness, "B8")
    assert b8.detail_reference == "30/S401"
    assert "S102 page 5 rev F" in " ".join(b8.citations)

    c1 = _row(readiness, "C1")
    assert c1.detail_reference == "30/S102"
    assert "S401 page 12 rev E" in " ".join(c1.citations)

    b12 = _row(readiness, "B12")
    assert b12.section == "200x100x5 RHJ"
    assert b12.section_family == "RHJ"
    assert b12.detail_reference is None
    assert {source["page_number"] for source in b12.sources} == {4, 5, 6}

    b15 = _row(readiness, "B15")
    assert b15.section == "250UC73"
    assert b15.section_family == "UC"
    assert b15.detail_reference == "38/S101"
    assert "S401 page 12 rev E" in " ".join(b15.citations)


def test_b1_composite_section_is_excluded_until_reviewed(setup):
    """B1's plate token is real evidence, but it does not make the whole member steel.

    The composite is left unresolved: the full printed section and every citation stay
    in the candidate row, and the readiness projection excludes it with the reason.
    """
    _, _, _, candidates, readiness = setup
    candidate = next(row for row in candidates.rows if row.mark == "B1")
    expected = "2/190x45 + 180x6 PL, M12 BOLTS STAGGERED - 600 CRS"
    assert candidate.section == expected
    assert candidate.citations == (
        "38958_60 Sarsfield Structural drawings.pdf S101 page 4 rev F",
        "38958_60 Sarsfield Structural drawings.pdf S102 page 5 rev F",
        "38958_60 Sarsfield Structural drawings.pdf S103 page 6 rev F",
    )

    assert "B1" not in {row.mark for row in readiness.rows}
    excluded = next(row for row in readiness.excluded if row.mark == "B1")
    assert excluded.section == expected
    assert excluded.section_state == SECTION_COMPOSITE
    assert excluded.section_family == FAMILY_COMPOSITE_MEMBER_PLATE
    assert "schedule category is unresolved" in excluded.reason
    assert "not a steel member candidate" in excluded.reason
    # The plate token is named, so the exclusion cannot be mistaken for "no plate".
    assert "180x6 PL" in excluded.reason


def test_plain_steel_plate_is_still_admitted():
    """The composite rule must not suppress a plain plate/flat-bar steel designation."""
    candidate = DesignMemberScheduleCandidate(
        mark="PL1", member_type="beam", member_types=("beam",),
        section="180x6 PL", sources=(), assembly_reference=None,
        assembly_references=(), assembly_reference_state="UNSTATED",
        a006_membership_status="NOT_ASSERTED", a006_membership_basis="NOT_STATED",
        length_mm=None, quantity=None, grid_reference=None, detail_reference=None,
        stated_dimensions=(), connection_references=(), field_observations=(),
        evidence_conflicts=(), enrichment_applied=False, location_evidence=(),
        member_relationships=(), level_contexts=(), grid_reference_state="UNSTATED",
        location_ambiguous=False, connectivity_ambiguous=False,
        location_evidence_applied=False, missing_evidence=(), conflicting_evidence=(),
        unresolved_fields=(), register_status="AGREED", candidate_status="CANDIDATE",
    )
    readiness = build_steel_schedule_readiness(DesignMemberScheduleCandidates(
        project_id="proj-synthetic", requested_assembly="A006", rows=(candidate,),
        excluded_rows=(), admitted_source_ids=(), excluded_sources=(),
        register_status_counts=(), register_row_count=1, generation_fingerprint=None,
        enrichment=EMPTY_ENRICHMENT, location_evidence=EMPTY_LOCATION_EVIDENCE,
        notes=(),
    ))
    assert [row.mark for row in readiness.rows] == ["PL1"]
    assert readiness.rows[0].section_family == "PLATE_OR_FLAT_BAR"


def test_f7_conflict_is_resolved_but_the_row_remains_incomplete(setup):
    """The three foundation schedules print the F7 section; S303 detail 23 does not.

    Detail 23 labels F7 at the footing and separately labels the 190x45 boundary joist.
    Once the joist size is removed from F7's section field, the schedule conflict is gone
    but the detail observation still states no section, so F7 stays INCOMPLETE.
    """
    _, _, register, candidates, readiness = setup
    f7 = register.row("F7")
    assert f7.status == "INCOMPLETE"
    assert f7.sections == ("125 SENTON POST IN 300Øx600D FTG",)
    assert f7.conflicts == ()
    s303 = [observation for observation in f7.observations
            if observation.page_number == 11]
    assert len(s303) == 1
    assert s303[0].section is None
    assert s303[0].detail_reference == "23/S101"

    excluded = next(row for row in candidates.excluded_rows if row.mark == "F7")
    assert excluded.status == "INCOMPLETE"
    assert "F7" not in {row.mark for row in readiness.rows}
    assert "F7" not in {row.mark for row in readiness.excluded}


def test_b17_conflict_is_resolved_but_the_row_remains_incomplete(setup):
    """S101-S103 all print B17 250x250x8 SHS, so the false section conflict is gone.

    S401 detail 38 labels B17 only "250 SHS" and the capture records no section there.
    The register therefore keeps B17 INCOMPLETE and the candidate projection excludes it;
    the readiness projection does not force it in.
    """
    _, _, register, candidates, readiness = setup
    b17 = register.row("B17")
    assert b17.status == "INCOMPLETE"
    assert b17.sections == ("250x250x8 SHS",)
    assert b17.conflicts == ()
    assert any(observation.section is None for observation in b17.observations)

    excluded = next(row for row in candidates.excluded_rows if row.mark == "B17")
    assert excluded.status == "INCOMPLETE"
    assert "B17" not in {row.mark for row in readiness.rows}


def test_supported_and_missing_field_states(setup):
    _, _, _, _, readiness = setup
    b16 = _row(readiness, "B16")
    assert dict(b16.field_states)["section"] == "SOURCE_CONFIRMED"
    assert dict(b16.field_states)["member_type"] == "SOURCE_CONFIRMED"
    assert dict(b16.field_states)["detail_reference"] == "SOURCE_CONFIRMED"
    assert dict(b16.field_states)["connection_reference"] == "SOURCE_CONFIRMED"
    assert dict(b16.field_states)["location"] == "SOURCE_CONFIRMED"

    b6 = _row(readiness, "B6")
    assert dict(b6.field_states)["detail_reference"] == "NOT_STATED"
    assert dict(b6.field_states)["grid_reference"] == "UNRESOLVED_OR_CONFLICTED"

    for row in readiness.rows:
        assert row.length_mm is None
        assert row.quantity is None
        assert row.grade is None
        assert row.connection_geometry is None
        assert row.assembly_reference is None
        assert row.a006_membership_status == "NOT_ASSERTED"
        assert "length_mm" in row.not_stated_fields
        assert "quantity" in row.not_stated_fields
        assert "grade" in row.not_stated_fields
        assert "connection_geometry" in row.not_stated_fields
        assert "length_mm" in row.blocking_gaps
        assert "quantity" in row.blocking_gaps
        assert "grade" in row.blocking_gaps
        assert "connection_geometry" in row.blocking_gaps

    # A stated dimension string is not a member length.
    f3 = next(row for row in readiness.excluded if row.mark == "F3")
    assert f3.section_family == "CONCRETE"


def test_conflicting_and_ambiguous_evidence_is_retained(setup):
    _, _, _, _, readiness = setup
    b8 = _row(readiness, "B8")
    assert b8.section == "230PFC"
    assert b8.detail_reference == "30/S401"
    assert b8.evidence_conflicts
    assert any("250PFC" in statement and "230PFC" in statement
               for statement in b8.evidence_conflicts)
    assert any(item["status"] == "CONFLICTED"
               for item in b8.member_relationships)

    c1 = _row(readiness, "C1")
    assert any(item["status"] == "CONFLICTED"
               for item in c1.member_relationships)
    assert any(item["status"] == "AMBIGUOUS"
               for item in c1.member_relationships)

    for mark in ("B6", "B8", "B16", "C1"):
        row = _row(readiness, mark)
        assert row.grid_reference is None
        assert row.grid_reference_state == "AMBIGUOUS"
        assert row.location_ambiguous is True
        assert "grid_reference" in row.unresolved_fields


# ======================================================================================
# 3. No fabrication, determinism, frozen generation.
# ======================================================================================
def test_fabrication_source_and_marks_are_absent(setup):
    _, _, register, _, readiness = setup
    admitted = set(register.admitted_source_ids)
    assert all(set(row.source_ids) <= admitted for row in readiness.rows)
    assert FABRICATION_COMPARISON_SOURCE_ID not in {
        source_id for row in readiness.rows for source_id in row.source_ids}
    assert not ({row.mark for row in readiness.rows}
                & {"054X", "054x", "055X", "CL006", "PL032", "PL052"})


def test_readiness_is_deterministic(setup):
    _, _, _, candidates, readiness = setup
    again = build_steel_schedule_readiness(candidates)
    assert json.dumps(readiness.as_mapping(), sort_keys=True) == json.dumps(
        again.as_mapping(), sort_keys=True)


def test_frozen_generation_is_unchanged(setup):
    _, generation, _, _, readiness = setup
    before = generation_fingerprint(generation)
    before_mapping = generation.as_mapping()
    before_rows = generation.schedule.rows
    assert readiness.generation_fingerprint == before
    assert generation_fingerprint(generation) == before
    assert generation.as_mapping() == before_mapping
    assert generation.schedule.rows == before_rows
    assert generation.schedule.rows == ()
    payload = readiness.as_mapping()
    assert payload["design_generation_impact"] == "NONE"
    assert payload["a006_schedule_populated"] is False
    assert payload["fabrication_ready"] is False
    assert payload["independent_verification"] is False
    assert payload["engineering_approved"] is False
