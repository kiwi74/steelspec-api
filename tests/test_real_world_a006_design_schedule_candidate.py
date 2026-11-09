"""A006 DESIGN MEMBER SCHEDULE CANDIDATES — THE READ-ONLY PROJECTION.

WHAT THIS PROVES
================
Only the design member register's AGREED rows are projected into a candidate schedule.
CONFLICTED, INCOMPLETE, MISSING_SECTION and SINGLE_SOURCE rows are excluded, not forced.
Every source citation survives unchanged, every unstated value stays null, and no row claims
A006 membership unless the design source itself explicitly states it. Fabrication sources are
excluded before projection. The projection is deterministic and does not mutate the frozen
design generation.
"""
from __future__ import annotations

import json
import os

os.environ.setdefault("SUPABASE_URL", "https://a006-schedule-candidate.test.supabase.co")
os.environ.setdefault(
    "SUPABASE_SERVICE_ROLE_KEY", "a006-schedule-candidate-placeholder-not-a-credential")

import pytest  # noqa: E402

from app.cad_engine.a006_design_generation import (  # noqa: E402
    design_source_schedule_for_project,
    generation_fingerprint,
)
from app.cad_engine.a006_design_member_register import (  # noqa: E402
    REGISTER_AGREED,
    REGISTER_CONFLICTED,
    REGISTER_INCOMPLETE,
    REGISTER_MISSING_SECTION,
    REGISTER_SINGLE_SOURCE,
    design_member_register_for_project,
)
from app.cad_engine.a006_design_schedule_candidate import (  # noqa: E402
    A006_MEMBERSHIP_ASSERTED_BY_SOURCE,
    A006_MEMBERSHIP_NOT_ASSERTED,
    CANDIDATE_STATUS,
    SOURCE_STATE_CONFLICTING,
    SOURCE_STATE_STATED,
    SOURCE_STATE_UNSTATED,
    design_member_schedule_candidates,
    design_member_schedule_candidates_for_project,
)
from app.cad_engine.a006_source_registry import (  # noqa: E402
    FABRICATION_COMPARISON_SOURCE_ID,
)
from tests.test_real_world_a006_source_role_gate import (  # noqa: E402
    FABS,
    PROJECT,
    STRUCTURAL,
    build_store,
    synthetic_page,
)


def _member(mark, section, *, member_type="beam", length_mm=None, quantity=None,
            grid_reference=None, detail_reference=None, assembly_reference=None):
    return {
        "mark": mark,
        "member_type": member_type,
        "section": section,
        "quantity": quantity,
        "length_mm": length_mm,
        "grid_reference": grid_reference,
        "detail_reference": detail_reference,
        "assembly_reference": assembly_reference,
    }


def _synthetic_store():
    return build_store([
        {
            "source": STRUCTURAL,
            "document_id": "doc-structural",
            "drawing_id": "drawing-structural",
            "pages": [
                synthetic_page(4, [
                    _member("B6", "250PFC"),
                    _member("B16", "75x5 SHS", detail_reference="38/S101"),
                    _member("C1", "89x5 SHS", member_type="column"),
                    _member("B13", None),
                    _member("B99", None),
                    _member("B77", "200UB30"),
                    _member("L1", "100x10FL", length_mm=1000, quantity=2,
                            assembly_reference="A006"),
                    _member("D1", "150UB18", length_mm=1000),
                    _member("D2", "150UB18", detail_reference="1/S101"),
                    _member("G1", "200UB30", grid_reference="A"),
                    _member("CJ1", "140x45 SG8 - 900 CRS", member_type="beam"),
                    _member("AS1", "200UB30", assembly_reference="A006"),
                    _member("X1", "180UB18", assembly_reference="A007"),
                ], drawing_number="S101", revision="F"),
                synthetic_page(5, [
                    _member("B6", "250PFC"),
                    _member("B16", "75x5 SHS", detail_reference="38/S101"),
                    _member("C1", "89x6 SHS", member_type="column"),
                    _member("B13", "400x190 BLOCK LINTEL"),
                    _member("L1", "100x10FL", length_mm=1000, quantity=2,
                            assembly_reference="A006"),
                    _member("D1", "150UB18", length_mm=2000),
                    _member("D2", "150UB18", detail_reference="2/S101"),
                    _member("G1", "200UB30", grid_reference="B"),
                    _member("CJ1", "140x45 SG8 - 900 CRS",
                            member_type="ceiling joist"),
                    _member("AS1", "200UB30", assembly_reference="A007"),
                    _member("X1", "180UB18", assembly_reference="A007"),
                ], drawing_number="S102", revision="F"),
            ],
        },
        {
            "source": FABS,
            "document_id": "doc-fabs",
            "drawing_id": "drawing-fabs",
            "pages": [synthetic_page(45, [
                _member("054X", "250x90PFC", assembly_reference="A006"),
            ], drawing_number="054x", revision="2")],
        },
    ])


@pytest.fixture(scope="module")
def setup():
    store = _synthetic_store()
    generation = design_source_schedule_for_project(PROJECT, "A006", repository=store)
    register = design_member_register_for_project(
        PROJECT, repository=store, generation=generation)
    projection = design_member_schedule_candidates(register)
    return store, generation, register, projection


def _candidate(projection, mark):
    return next(row for row in projection.rows if row.mark == mark)


# ======================================================================================
# 1. Eligibility: only AGREED rows, and the count is derived at runtime.
# ======================================================================================
def test_only_agreed_rows_are_projected(setup):
    _, _, register, projection = setup
    eligible = {
        row.mark for row in register.rows
        if row.status == REGISTER_AGREED
        and len(row.sections) == 1 and row.sections[0]
    }
    assert {row.mark for row in projection.rows} == eligible
    assert projection.as_mapping()["eligible_row_count"] == len(eligible)
    assert projection.as_mapping()["eligible_row_count"] == len(projection.rows)
    assert all(row.register_status == REGISTER_AGREED for row in projection.rows)
    assert all(row.candidate_status == CANDIDATE_STATUS for row in projection.rows)


def test_conflicted_incomplete_missing_and_single_source_are_excluded(setup):
    _, _, register, projection = setup
    excluded = {row.mark: row for row in projection.excluded_rows}
    assert set(excluded) == {"B13", "B77", "B99", "C1"}
    assert excluded["C1"].status == REGISTER_CONFLICTED
    assert excluded["B13"].status == REGISTER_INCOMPLETE
    assert excluded["B99"].status == REGISTER_MISSING_SECTION
    assert excluded["B77"].status == REGISTER_SINGLE_SOURCE
    assert "section conflict" in excluded["C1"].reason
    assert "no section" in excluded["B13"].reason
    assert "no stated section" in excluded["B99"].reason
    assert "single-page" in excluded["B77"].reason
    assert not ({row.mark for row in projection.rows}
                & {"B13", "B77", "B99", "C1"})
    # Every register row is accounted for exactly once.
    assert (len(projection.rows) + len(projection.excluded_rows)
            == len(register.rows))


# ======================================================================================
# 2. Provenance survives unchanged.
# ======================================================================================
def test_source_provenance_is_preserved(setup):
    _, _, register, projection = setup
    for candidate in projection.rows:
        row = register.row(candidate.mark)
        assert candidate.section == row.sections[0]
        assert candidate.citations == tuple(
            source.citation for source in candidate.sources)
        assert {source.citation for source in candidate.sources} == set(
            row.page_citations)
        by_citation = {source.citation: source for source in candidate.sources}
        for observation in row.observations:
            source = by_citation[observation.citation]
            assert source.source_id == observation.source_id
            assert source.document_id == observation.document_id
            assert source.drawing_id == observation.drawing_id
            assert source.drawing_number == observation.drawing_number
            assert source.revision == observation.revision
            assert source.page_number == observation.page_number

    b6 = _candidate(projection, "B6")
    assert set(b6.drawing_numbers) == {"S101", "S102"}
    assert set(b6.revisions) == {"F"}
    assert set(b6.page_numbers) == {4, 5}
    assert {source.drawing_number for source in b6.sources} == {"S101", "S102"}
    assert {source.revision for source in b6.sources} == {"F"}
    assert {source.page_number for source in b6.sources} == {4, 5}
    b16 = _candidate(projection, "B16")
    assert b16.detail_reference == "38/S101"


# ======================================================================================
# 3. Missing and conflicting values remain null and are named.
# ======================================================================================
def test_missing_values_remain_null(setup):
    _, _, _, projection = setup
    b6 = _candidate(projection, "B6")
    assert b6.length_mm is None
    assert b6.quantity is None
    assert b6.grid_reference is None
    assert b6.detail_reference is None
    assert set(b6.missing_evidence) == {
        "length_mm", "quantity", "grid_reference", "detail_reference"}
    assert b6.conflicting_evidence == ()

    b16 = _candidate(projection, "B16")
    assert b16.detail_reference == "38/S101"
    assert set(b16.missing_evidence) == {"length_mm", "quantity", "grid_reference"}


def test_disagreeing_values_are_not_chosen(setup):
    _, _, _, projection = setup
    d1 = _candidate(projection, "D1")
    assert d1.section == "150UB18"
    assert d1.length_mm is None
    assert "length_mm" in d1.conflicting_evidence
    assert "length_mm" in d1.unresolved_fields

    d2 = _candidate(projection, "D2")
    assert d2.detail_reference is None
    assert "detail_reference" in d2.conflicting_evidence

    grid = _candidate(projection, "G1")
    assert grid.grid_reference is None
    assert "grid_reference" in grid.conflicting_evidence

    member_type = _candidate(projection, "CJ1")
    assert member_type.member_type is None
    assert "member_type" in member_type.conflicting_evidence
    assert member_type.member_types == ("beam", "ceiling joist")


# ======================================================================================
# 4. Assembly reference and A006 membership are never inferred.
# ======================================================================================
def test_assembly_reference_and_a006_membership(setup):
    _, _, _, projection = setup
    # Unstated: null and NOT_ASSERTED.
    b6 = _candidate(projection, "B6")
    assert b6.assembly_reference is None
    assert b6.assembly_reference_state == SOURCE_STATE_UNSTATED
    assert b6.a006_membership_status == A006_MEMBERSHIP_NOT_ASSERTED
    assert b6.a006_membership_basis == "NOT_STATED"

    # Explicit A006: retained verbatim; the SOURCE asserts it, not this projection.
    l1 = _candidate(projection, "L1")
    assert l1.assembly_reference == "A006"
    assert l1.assembly_reference_state == SOURCE_STATE_STATED
    assert l1.a006_membership_status == A006_MEMBERSHIP_ASSERTED_BY_SOURCE
    assert l1.a006_membership_basis == "SOURCE_STATEMENT"

    # Explicit other assembly: retained, but A006 is not asserted.
    x1 = _candidate(projection, "X1")
    assert x1.assembly_reference == "A007"
    assert x1.a006_membership_status == A006_MEMBERSHIP_NOT_ASSERTED
    assert x1.a006_membership_basis == "SOURCE_STATES_OTHER_ASSEMBLY"

    # Conflicting source statements: no value chosen, no A006 claim.
    as1 = _candidate(projection, "AS1")
    assert as1.assembly_reference is None
    assert as1.assembly_reference_state == SOURCE_STATE_CONFLICTING
    assert as1.a006_membership_status == A006_MEMBERSHIP_NOT_ASSERTED
    assert as1.a006_membership_basis == "CONFLICTING_SOURCE_STATEMENT"
    assert "assembly_reference" in as1.conflicting_evidence


# ======================================================================================
# 5. Fabrication sources and marks never enter.
# ======================================================================================
def test_no_fabrication_mark_or_source_is_admitted(setup):
    _, _, register, projection = setup
    marks = {row.mark for row in projection.rows}
    assert "054X" not in marks
    assert FABS.source_id not in {source.source_id
                                  for row in projection.rows
                                  for source in row.sources}
    assert [source.source_id for source in register.excluded_sources] == [
        FABS.source_id]
    assert [source.source_id for source in projection.excluded_sources] == [
        FABS.source_id]
    assert projection.as_mapping()["excluded_sources"][0]["role"] == (
        "FABRICATION_COMPARISON")


# ======================================================================================
# 6. Determinism and frozen-generation invariance.
# ======================================================================================
def test_projection_is_deterministic(setup):
    store, generation, register, projection = setup
    again = design_member_schedule_candidates(register)
    assert json.dumps(projection.as_mapping(), sort_keys=True) == json.dumps(
        again.as_mapping(), sort_keys=True)
    rebuilt = design_member_register_for_project(
        PROJECT, repository=store, generation=generation)
    rebuilt_projection = design_member_schedule_candidates(rebuilt)
    assert json.dumps(projection.as_mapping(), sort_keys=True) == json.dumps(
        rebuilt_projection.as_mapping(), sort_keys=True)


def test_frozen_generation_is_unchanged(setup):
    _, generation, register, projection = setup
    before_mapping = generation.as_mapping()
    before_fingerprint = generation_fingerprint(generation)
    before_rows = generation.schedule.rows
    assert projection.generation_fingerprint == before_fingerprint
    assert register.generation_fingerprint == before_fingerprint
    # Building the projection again cannot touch the generation.
    design_member_schedule_candidates(register)
    assert generation.as_mapping() == before_mapping
    assert generation_fingerprint(generation) == before_fingerprint
    assert generation.schedule.rows == before_rows
    assert projection.as_mapping()["design_generation_impact"] == "NONE"
    assert projection.as_mapping()["independent_verification"] is False
    assert projection.as_mapping()["fabrication_ready"] is False


# ======================================================================================
# 7. The real corrected register.
# ======================================================================================
def test_real_register_projects_exactly_its_agreed_rows():
    from tests.test_real_world_a006_design_source_extraction import (
        capture_available, design_store, generate,
    )
    if not capture_available():
        pytest.skip("the real design captures are not present")
    store = design_store()
    generation = generate()
    register = design_member_register_for_project(
        store.project_id, repository=store, generation=generation)
    projection = design_member_schedule_candidates_for_project(
        store.project_id, repository=store, generation=generation)

    eligible = {
        row.mark for row in register.rows
        if row.status == REGISTER_AGREED
        and len(row.sections) == 1 and row.sections[0]
    }
    # The count is derived at runtime from the register; it is not a constant.
    assert projection.as_mapping()["eligible_row_count"] == len(eligible)
    assert {row.mark for row in projection.rows} == eligible
    assert {"B6", "B16", "C1", "B12", "B15", "B1", "B3", "B4", "B9",
            "B13", "C3", "F2", "F5", "FS1", "J1", "J2", "P1", "R1", "R2",
            "W2"} <= eligible
    assert "B17" not in eligible
    assert "F7" not in eligible
    b17_excluded = next(row for row in projection.excluded_rows if row.mark == "B17")
    assert b17_excluded.status == REGISTER_INCOMPLETE
    assert b17_excluded.sections == ("250x250x8 SHS",)
    f7_excluded = next(row for row in projection.excluded_rows if row.mark == "F7")
    assert f7_excluded.status == REGISTER_INCOMPLETE
    assert f7_excluded.sections == ("125 SENTON POST IN 300Øx600D FTG",)

    assert all(row.assembly_reference is None for row in projection.rows)
    assert all(row.a006_membership_status == A006_MEMBERSHIP_NOT_ASSERTED
               for row in projection.rows)
    assert all(row.a006_membership_basis == "NOT_STATED"
               for row in projection.rows)

    fabrication_marks = {"054X", "054x", "055X", "CL006", "PL032", "PL052"}
    assert not ({row.mark for row in projection.rows} & fabrication_marks)
    fabrication_source = FABRICATION_COMPARISON_SOURCE_ID
    assert fabrication_source not in {
        source.source_id for row in projection.rows for source in row.sources}

    b6 = _candidate(projection, "B6")
    assert b6.section == "250PFC"
    assert b6.length_mm is None
    assert b6.quantity is None
    assert b6.grid_reference is None
    assert b6.detail_reference is None

    b16 = _candidate(projection, "B16")
    assert b16.section == "75x5 SHS"
    assert b16.detail_reference == "38/S101"

    c1 = _candidate(projection, "C1")
    assert c1.section == "89x6 SHS"

    b12 = _candidate(projection, "B12")
    assert b12.section == "200x100x5 RHJ"
    assert b12.member_type == "beam"
    assert b12.detail_reference is None

    b15 = _candidate(projection, "B15")
    assert b15.section == "250UC73"
    assert b15.member_type == "beam"
    assert b15.detail_reference == "38/S101"

    expected_b1_b3_b4_b9 = {
        "B1": "2/190x45 + 180x6 PL, M12 BOLTS STAGGERED - 600 CRS",
        "B3": "2/190x45 SG8",
        "B4": "2/140x45 SG8",
        "B9": "2/290x45 SG8",
    }
    for mark, section in expected_b1_b3_b4_b9.items():
        candidate = _candidate(projection, mark)
        assert candidate.section == section, mark
        assert candidate.member_type == "beam", mark
        assert candidate.detail_reference is None, mark
        assert candidate.length_mm is None, mark
        assert candidate.quantity is None, mark
        assert candidate.grid_reference is None, mark

    c3 = _candidate(projection, "C3")
    assert c3.section == "3/90x45 SG8"
    assert c3.member_type == "column"

    f2 = _candidate(projection, "F2")
    assert f2.section == "400Wx300D STRIP FOOTING"
    assert f2.member_type == "foundation"
    assert f2.detail_reference == "7/S301"
    assert f2.grid_reference is None

    f5 = _candidate(projection, "F5")
    assert f5.section == "1000SQx300 PAD"
    assert f5.member_type == "foundation"

    fs1 = _candidate(projection, "FS1")
    assert fs1.section == (
        "125 RIBS - 900 CRS + 25 TIMBER + 100 TOPPING, 1 LAYER SE62 MESH - 30 TOP CVR")
    assert fs1.member_type == "floor slab"

    for mark, section in (("J1", "240x45 SG8 - 400 CRS"),
                          ("J2", "190x45 SG8 - 400 CRS")):
        candidate = _candidate(projection, mark)
        assert candidate.section == section, mark
        assert candidate.member_type == "joist", mark

    for mark, section in (("R1", "140x45 SG8 - 900 CRS"),
                          ("R2", "240x45 SG8 - 450 CRS")):
        candidate = _candidate(projection, mark)
        assert candidate.section == section, mark
        # The schedules name the same members as both "beam" and "rafter/roof member";
        # the projection keeps that disagreement visible rather than choosing one.
        assert candidate.member_type is None, mark
        assert "member_type" in candidate.conflicting_evidence, mark

    p1 = _candidate(projection, "P1")
    assert p1.section == "400Ø PILE"
    assert p1.member_type == "pile"
    assert p1.detail_reference is None
    assert p1.length_mm is None
    assert "detail_reference" in p1.conflicting_evidence

    w2 = _candidate(projection, "W2")
    assert w2.section == "200 BLOCK WALL , HD16 - 400 (V), HD12 - 400 (H)"
    assert w2.member_type == "wall"

    b13 = _candidate(projection, "B13")
    assert b13.section == "400x190 BLOCK LINTEL, 4 - D12 + R6 STPS - 200 CRS"
    assert b13.member_type == "beam"

    assert projection.generation_fingerprint == generation_fingerprint(generation)
    # The real design generation is still EMPTY: no design page states A006.
    assert generation.schedule.rows == ()
    assert generation.generation_status == "EMPTY"
