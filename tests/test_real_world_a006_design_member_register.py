"""A006 DESIGN MEMBER REGISTER — DESIGN INVENTORY WITH PAGE-LEVEL CONFLICTS.

WHAT THIS PROVES
================
The register reads only admitted design sources and records every captured member/section
observation by mark, with source/page/revision citations. It does not choose a section,
assign A006 membership, invent lengths/positions or mutate the frozen generation. Marks whose
captured sections conflict are CONFLICTED; missing sections are MISSING_SECTION; one section
plus a missing observation is INCOMPLETE. Fabrication sources are excluded before any row is
read.

The synthetic conflict below exercises the conflict-reporting path independently of the real
captures: a disagreement must stay visible and must not be silently resolved. The real
S100-S103 readings were checked against the original page images; those capture errors are
corrected by a later attempt (see the real-capture test at the end of this file), so the real
register no longer reports B6/B16/C1 as section conflicts.
"""
from __future__ import annotations

import json
import os

os.environ.setdefault("SUPABASE_URL", "https://a006-member-register.test.supabase.co")
os.environ.setdefault(
    "SUPABASE_SERVICE_ROLE_KEY", "a006-member-register-placeholder-not-a-credential")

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
from tests.test_real_world_a006_source_role_gate import (  # noqa: E402
    FABS,
    PROJECT,
    STRUCTURAL,
    build_store,
    synthetic_member,
    synthetic_page,
)


def _member(mark, section, *, member_type="beam", detail=None):
    return {
        "mark": mark,
        "member_type": member_type,
        "section": section,
        "quantity": None,
        "length_mm": None,
        "grid_reference": None,
        "detail_reference": detail,
        "assembly_reference": None,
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
                    _member("B8", "230PFC", detail="30/S401"),
                    _member("B16", "75x5 SHS", detail="38/S401"),
                    _member("C1", "89x5 SHS", member_type="column"),
                    _member("B13", None),
                    _member("B1", None),
                ], drawing_number="S101", revision="F"),
                synthetic_page(5, [
                    _member("B6", "200PFC"),
                    _member("B8", "230PFC", detail="30/S401"),
                    _member("B16", "75x6 SHS", detail="38/S401"),
                    _member("C1", "89x6 SHS", member_type="column"),
                    _member("B13", "400x190 BLOCK LINTEL"),
                    _member("B1", "2/190x45 SG8"),
                ], drawing_number="S102", revision="F"),
            ],
        },
        {
            "source": FABS,
            "document_id": "doc-fabs",
            "drawing_id": "drawing-fabs",
            "pages": [synthetic_page(44, [
                synthetic_member("054x", "250x90PFC", 8178, 1,
                                 assembly_reference="A006"),
            ], drawing_number="054x", revision="2")],
        },
    ])


@pytest.fixture(scope="module")
def setup():
    store = _synthetic_store()
    generation = design_source_schedule_for_project(
        PROJECT, "A006", repository=store)
    register = design_member_register_for_project(
        PROJECT, repository=store, generation=generation)
    return store, generation, register


# ======================================================================================
# 1. Conflicts, missing data and no silent choice.
# ======================================================================================
def test_conflicting_sections_are_reported_not_resolved(setup):
    _, _, register = setup
    row = register.row("B6")
    assert row.status == REGISTER_CONFLICTED
    assert row.sections == ("200PFC", "250PFC")
    assert len(row.conflicts) == 1
    conflict = row.conflicts[0]
    assert conflict.field == "section"
    assert conflict.values == ("200PFC", "250PFC")
    assert any("S101" in citation and "page 4" in citation
               for citation in conflict.citations)
    assert any("S102" in citation and "page 5" in citation
               for citation in conflict.citations)
    # No section is chosen: the row carries BOTH values, not one.
    assert not hasattr(row, "section")
    assert "no section is preferred" in conflict.statement


def test_agreeing_sections_are_marked_agreed(setup):
    _, _, register = setup
    row = register.row("B8")
    assert row.status == REGISTER_AGREED
    assert row.sections == ("230PFC",)
    assert row.source_ids == (STRUCTURAL.source_id,)
    assert len(row.observations) == 2


def test_b16_and_c1_capture_conflicts_are_visible(setup):
    _, _, register = setup
    b16 = register.row("B16")
    assert b16.status == REGISTER_CONFLICTED
    assert b16.sections == ("75x5 SHS", "75x6 SHS")
    c1 = register.row("C1")
    assert c1.status == REGISTER_CONFLICTED
    assert c1.sections == ("89x5 SHS", "89x6 SHS")


def test_one_section_plus_missing_section_is_incomplete(setup):
    _, _, register = setup
    b13 = register.row("B13")
    assert b13.status == REGISTER_INCOMPLETE
    assert b13.sections == ("400x190 BLOCK LINTEL",)
    assert "section" not in b13.missing_fields
    b1 = register.row("B1")
    assert b1.status == REGISTER_INCOMPLETE
    assert b1.sections == ("2/190x45 SG8",)


def test_missing_section_is_explicit(setup):
    store = build_store([{
        "source": STRUCTURAL, "document_id": "doc-structural",
        "drawing_id": "drawing-structural",
        "pages": [synthetic_page(4, [_member("B13", None)],
                                 drawing_number="S101", revision="F")],
    }])
    register = design_member_register_for_project(PROJECT, repository=store)
    row = register.row("B13")
    assert row.status == REGISTER_MISSING_SECTION
    assert row.sections == ()
    assert "section" in row.missing_fields


def test_missing_length_quantity_location_and_detail_are_visible(setup):
    _, _, register = setup
    b8 = register.row("B8")
    assert "length_mm" in b8.missing_fields
    assert "quantity" in b8.missing_fields
    assert "grid_reference" in b8.missing_fields
    assert "detail_reference" not in b8.missing_fields  # detail="30/S401"


def test_single_source_row_is_not_mistaken_for_agreement():
    store = build_store([{
        "source": STRUCTURAL, "document_id": "doc-structural",
        "drawing_id": "drawing-structural",
        "pages": [synthetic_page(4, [_member("B8", "230PFC")],
                                 drawing_number="S101", revision="F")],
    }])
    register = design_member_register_for_project(PROJECT, repository=store)
    assert register.row("B8").status == REGISTER_SINGLE_SOURCE


# ======================================================================================
# 2. Source-role gate: fabrication cannot enter the register.
# ======================================================================================
def test_fabrication_source_is_excluded_before_rows_are_read(setup):
    _, _, register = setup
    assert register.admitted_source_ids == (STRUCTURAL.source_id,)
    assert "054x" not in {row.mark for row in register.rows}
    assert [source.source_id for source in register.excluded_sources] == [
        FABS.source_id]
    assert register.excluded_sources[0].role == "FABRICATION_COMPARISON"
    assert register.excluded_sources[0].code == "A006_SOURCE_REFUSED_ROLE_PROHIBITED"


def test_no_assembly_membership_is_inferred(setup):
    _, _, register = setup
    for row in register.rows:
        assert row.assembly_references == ()
        assert row.as_mapping()["assembly_membership_asserted"] is False


def test_register_does_not_mutate_the_frozen_generation(setup):
    _, generation, register = setup
    assert register.generation_fingerprint == generation_fingerprint(generation)
    assert register.as_mapping()["design_generation_impact"] == "NONE"
    assert generation.schedule.rows == ()
    assert generation_fingerprint(generation) == register.generation_fingerprint


def test_register_is_json_serialisable(setup):
    _, _, register = setup
    payload = register.as_mapping()
    encoded = json.dumps(payload, sort_keys=True)
    decoded = json.loads(encoded)
    assert decoded["schema"] == "steelspec-a006-design-member-register-1"
    assert decoded["status_counts"][REGISTER_CONFLICTED] >= 3
    assert decoded["row_count"] == len(register.rows)


# ======================================================================================
# 3. Real captures, when present.
# ======================================================================================
def test_real_design_captures_reflect_the_source_verified_readings():
    """The real register reads the corrected attempts, not the misread ones.

    S100-S103 all state B6 250PFC, B16 75x5 SHS and C1 89x6 SHS. The S401 detail-38
    correction supplies B16's missing section. A later S101-S103 re-read corrects B12,
    B15 and B17 to the values every schedule page prints, a further re-read corrects
    B1, B3, B4 and B9 the same way, a final re-read corrects C3, F2, F5 and the F7
    schedule cells, and the last re-read corrects FS1, J1, J2, P1, R1, R2 and W2, plus
    B13's S101 section. Every correction is a later capture attempt; the original AI
    readings stay in the history. F7 remains INCOMPLETE because S303 detail 23 states no
    section; B17 remains INCOMPLETE because S401 detail 38 prints only "250 SHS".
    """
    from tests.test_real_world_a006_design_source_extraction import (
        CORRECTION_RUN_MODEL,
        capture_available,
        design_store,
        generate,
    )
    if not capture_available():
        pytest.skip("the real design captures are not present")
    store = design_store()
    generation = generate()
    register = design_member_register_for_project(
        store.project_id, repository=store, generation=generation)
    marks = {row.mark for row in register.rows}
    assert {"B6", "B8", "B16", "C1"} <= marks

    b6 = register.row("B6")
    assert b6.status == REGISTER_AGREED
    assert b6.sections == ("250PFC",)
    assert b6.conflicts == ()
    assert {observation.page_number for observation in b6.observations} == {4, 5, 6}

    c1 = register.row("C1")
    assert c1.status == REGISTER_AGREED
    assert c1.sections == ("89x6 SHS",)
    assert c1.conflicts == ()
    assert {observation.page_number for observation in c1.observations} == {3, 4, 5, 6}

    b16 = register.row("B16")
    assert b16.status == REGISTER_AGREED
    assert b16.sections == ("75x5 SHS",)
    assert b16.conflicts == ()
    assert {observation.page_number for observation in b16.observations} == {
        4, 5, 6, 12}
    assert all(observation.section == "75x5 SHS" for observation in b16.observations)

    # S101-S103 all print the same B12/B15/B17 sections. The earlier conflicting readings
    # were capture errors; the later attempt records the printed values.
    b12 = register.row("B12")
    assert b12.status == REGISTER_AGREED
    assert b12.sections == ("200x100x5 RHJ",)
    assert b12.conflicts == ()
    assert {observation.page_number for observation in b12.observations} == {4, 5, 6}
    assert all(observation.section == "200x100x5 RHJ" for observation in b12.observations)

    b15 = register.row("B15")
    assert b15.status == REGISTER_AGREED
    assert b15.sections == ("250UC73",)
    assert b15.conflicts == ()
    assert {observation.page_number for observation in b15.observations} == {
        4, 5, 6, 12}
    assert all(observation.section == "250UC73" for observation in b15.observations)

    # B17's schedule cells now agree, but S401 detail 38 labels it only "250 SHS" and the
    # capture records no section there. The row is therefore INCOMPLETE, not forced to
    # AGREED just to increase schedule coverage.
    b17 = register.row("B17")
    assert b17.status == REGISTER_INCOMPLETE
    assert b17.sections == ("250x250x8 SHS",)
    assert b17.conflicts == ()
    assert {observation.page_number for observation in b17.observations} == {4, 5, 6, 12}
    s401_b17 = [observation for observation in b17.observations
                if observation.page_number == 12]
    assert len(s401_b17) == 1
    assert s401_b17[0].section is None
    assert s401_b17[0].detail_reference == "38/S101"

    # The same later re-read establishes the B1/B3/B4/B9 schedule cells.
    expected_b1_b3_b4_b9 = {
        "B1": "2/190x45 + 180x6 PL, M12 BOLTS STAGGERED - 600 CRS",
        "B3": "2/190x45 SG8",
        "B4": "2/140x45 SG8",
        "B9": "2/290x45 SG8",
    }
    for mark, section in expected_b1_b3_b4_b9.items():
        row = register.row(mark)
        assert row.status == REGISTER_AGREED, mark
        assert row.sections == (section,), mark
        assert row.conflicts == (), mark
        assert {observation.page_number for observation in row.observations} == {
            4, 5, 6}, mark
        assert all(observation.section == section for observation in row.observations), mark

    # The later C3/F2/F5/F7 re-read establishes the schedule cells. F7's S303
    # detail-23 observation states no section, so F7 remains INCOMPLETE and is not
    # forced into the candidate schedule.
    for mark, section, pages in (
            ("C3", "3/90x45 SG8", {4, 5, 6}),
            ("F2", "400Wx300D STRIP FOOTING", {3, 4, 6}),
            ("F5", "1000SQx300 PAD", {3, 4, 6})):
        row = register.row(mark)
        assert row.status == REGISTER_AGREED, mark
        assert row.sections == (section,), mark
        assert row.conflicts == (), mark
        assert {observation.page_number for observation in row.observations} == pages, mark
        assert all(observation.section == section for observation in row.observations), mark

    f7 = register.row("F7")
    assert f7.status == REGISTER_INCOMPLETE
    assert f7.sections == ("125 SENTON POST IN 300Øx600D FTG",)
    assert f7.conflicts == ()
    assert {observation.page_number for observation in f7.observations} == {3, 4, 6, 11}
    s303_f7 = [observation for observation in f7.observations
               if observation.page_number == 11]
    assert len(s303_f7) == 1
    assert s303_f7[0].section is None
    assert s303_f7[0].detail_reference == "23/S101"

    # The final re-read establishes the remaining seven schedule marks.
    for mark, section, pages in (
            ("FS1", "125 RIBS - 900 CRS + 25 TIMBER + 100 TOPPING, 1 LAYER SE62 MESH - 30 TOP CVR", {4, 6}),
            ("J1", "240x45 SG8 - 400 CRS", {4, 5, 6}),
            ("J2", "190x45 SG8 - 400 CRS", {4, 5, 6}),
            ("R1", "140x45 SG8 - 900 CRS", {4, 5, 6}),
            ("R2", "240x45 SG8 - 450 CRS", {4, 5, 6}),
            ("W2", "200 BLOCK WALL , HD16 - 400 (V), HD12 - 400 (H)", {3, 4, 5, 6})):
        row = register.row(mark)
        assert row.status == REGISTER_AGREED, mark
        assert row.sections == (section,), mark
        assert row.conflicts == (), mark
        assert {observation.page_number for observation in row.observations} == pages, mark
        assert all(observation.section == section for observation in row.observations), mark

    p1 = register.row("P1")
    assert p1.status == REGISTER_AGREED
    assert p1.sections == ("400Ø PILE",)
    assert p1.conflicts == ()
    assert {observation.page_number for observation in p1.observations} == {
        3, 4, 5, 6, 10}
    assert all(observation.section == "400Ø PILE" for observation in p1.observations)

    b13 = register.row("B13")
    assert b13.status == REGISTER_AGREED
    assert b13.sections == ("400x190 BLOCK LINTEL, 4 - D12 + R6 STPS - 200 CRS",)
    assert b13.conflicts == ()
    assert {observation.page_number for observation in b13.observations} == {4, 5, 6}
    assert all(observation.section ==
               "400x190 BLOCK LINTEL, 4 - D12 + R6 STPS - 200 CRS"
               for observation in b13.observations)

    real_fabrication_marks = {"054X", "054x", "055X", "CL006", "PL032", "PL052"}
    assert not (marks & real_fabrication_marks)
    assert register.generation_fingerprint == generation_fingerprint(generation)

    # The corrections did not overwrite the original AI readings: both attempts stand in
    # the capture history, and only the later one is authoritative for pages 3-6, 10, 11 and 12.
    structural_drawing_id = next(
        drawing["id"] for drawing_set in store.drawing_sets_for_project(store.project_id)
        for drawing in store.drawings_for_drawing_set(drawing_set["id"])
        if drawing["file_name"] == "38958_60 Sarsfield Structural drawings.pdf")
    rows = store.page_extraction_captures_for_drawing(structural_drawing_id)
    corrected_pages = {
        row["page_number"] for row in rows if row["model"] == CORRECTION_RUN_MODEL}
    assert corrected_pages == {3, 4, 5, 6, 10, 11, 12}
    first_run_b6 = [
        member["section"]
        for row in rows
        if row["page_number"] == 5 and row["model"] != CORRECTION_RUN_MODEL
        for member in row["payload"]["raw_members"] if member["mark"] == "B6"
    ]
    assert first_run_b6 == ["200PFC"]
    first_run_s401_b16 = [
        member["section"]
        for row in rows
        if row["page_number"] == 12 and row["model"] != CORRECTION_RUN_MODEL
        for member in row["payload"]["raw_members"] if member["mark"] == "B16"
    ]
    assert first_run_s401_b16 == [None]
