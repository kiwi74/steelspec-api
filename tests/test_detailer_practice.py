"""Detailer Practice Layer — pilot rule R1 (standard hole diameter) on the real SS-PT-0014.

Policy (Chad, 9 Nov 2026): assume per cited standard practice and flag, instead of block.
Every assumption must carry a rule id, a source citation and visible flagging; conflicted
fields stay blocked; a printed value always wins; nothing is applied unless a profile enables
the rule.

The part under test is the real package's SS-PT-0014 (detail 41/S101, S402 p13 rev B) with the
field values recorded in the final M39 package registers (plate 350 x 250 x 10, four printed
hole centres, 4 x M16, bolt grade CONFLICTED by M30B).  No database, Storage, network, secret
or fabrication-side document is used.
"""
from __future__ import annotations

import dataclasses
import datetime
import inspect
import os

os.environ.setdefault("SUPABASE_URL", "https://practice.test.supabase.co")
os.environ.setdefault(
    "SUPABASE_SERVICE_ROLE_KEY", "practice-placeholder-not-a-credential")

import pytest  # noqa: E402
from pypdf import PdfReader  # noqa: E402

from app.cad_engine import detailer_practice as dp  # noqa: E402
from app.cad_engine.drawing_production_engine import (  # noqa: E402
    REVIEW_BANNER,
    build_part_drawing_model,
    generate_drawing_package,
    render_part_drawing,
)
from tests.test_real_world_m8_package_model_integration import (  # noqa: E402
    _build_real,
)

DATE = datetime.date(2026, 11, 9)
CENTRES = [[170, 40], [320, 40], [170, 210], [320, 210]]
PROFILE = dp.PILOT_PROFILE


@pytest.fixture(scope="module")
def package():
    return _build_real()


def _pt0014(package, **overrides):
    base = next(p for p in package.parts if p.part_id == "SS-PT-0014")
    values = dict(
        outline_length_mm=350, outline_width_mm=250, outline_thickness_mm=10,
        hole_count=4, hole_diameter_mm=None, hole_centres_mm=CENTRES,
        bolt_quantity=4, bolt_size="M16", bolt_grade="8.8",
        gate_c={"allowed": True},
        conflicted_fields=("bolt_grade",),
        field_status={"bolt_grade": "CONFLICTED"},
        conflict_statements={"bolt_grade": "anchor grade not printed on detail 41/S101"},
    )
    values.update(overrides)
    return dataclasses.replace(base, **values)


# ----------------------------------------------------------------------------- rule table
@pytest.mark.parametrize("size, expected", [
    ("M12", 14), ("M16", 18), ("M20", 22), ("M24", 26), ("M30", 33), ("M36", 39),
    ("M16 8.8", 18), ("M20x60", 22), (" m16", 18)])
def test_standard_hole_table(size, expected):
    assert dp.standard_hole_diameter_mm(size) == expected


@pytest.mark.parametrize("size", ["M22", "M10", "M160", "16", "", None, 16, "HD-BOLT"])
def test_unlisted_or_unparseable_sizes_are_never_extrapolated(size):
    assert dp.standard_hole_diameter_mm(size) is None


def test_rule_is_cited_unreviewed_and_design_source_clean():
    rule = dp.RULES["R1"]
    assert rule.citation and "AS 4100" in rule.citation
    assert rule.reviewed is False  # becomes True only after the reviewer signs it off
    text = " ".join(str(v) for v in rule.as_mapping().values()).upper()
    for forbidden in ("ASSY", "FAB", "ISO", "GA.PDF"):
        assert forbidden not in text.replace("FABRICATOR", "")


# ------------------------------------------------------------------ default is unchanged
def test_default_behaviour_is_unchanged_without_a_profile(package):
    model = build_part_drawing_model(package, _pt0014(package))
    assert model.holes == ()
    assert model.assumptions == ()
    assert "assumptions" not in model.as_mapping()
    assert all(not view.holes for view in model.views)
    assert all("holes_assumed" not in view.as_mapping() for view in model.views)
    fastener = next(c for c in model.callouts if c.kind == "FASTENER")
    assert "HOLE DIAMETER NOT STATED" in fastener.text


def test_generate_drawing_package_accepts_an_optional_profile():
    assert inspect.signature(generate_drawing_package).parameters["practice"].default is None
    assert inspect.signature(build_part_drawing_model).parameters["practice"].default is None


# ---------------------------------------------------------------------- R1 applied, flagged
def test_r1_draws_holes_with_an_assumed_diameter_and_flags_it(package):
    model = build_part_drawing_model(package, _pt0014(package), practice=PROFILE)
    assert len(model.holes) == 4
    assert {hole[2] for hole in model.holes} == {18.0}
    assert [hole[:2] for hole in model.holes] == [tuple(map(float, c)) for c in CENTRES]
    (assumption,) = model.assumptions
    assert assumption.status == dp.STATUS_ASSUMED
    assert assumption.status not in ("FACT", "DERIVED")
    assert assumption.rule_id == "R1" and assumption.value == 18.0
    assert assumption.source_citation and "AS 4100" in assumption.source_citation
    assert "CONFIRM AT ENGINEER APPROVAL" in assumption.drawing_text()
    front = next(view for view in model.views if view.kind == "FRONT")
    assert front.holes_assumed is True
    assert front.as_mapping()["holes_assumed"] is True
    callout = next(c for c in model.callouts if c.kind == "ASSUMPTION")
    assert callout.classification == dp.STATUS_ASSUMED
    assert callout.supported is False  # an assumption is never "supported evidence"
    assert any(note.startswith("ASSUMED (R1)") for note in model.notes)
    assert model.as_mapping()["assumptions"][0]["rule_id"] == "R1"


def test_a_printed_diameter_always_wins(package):
    model = build_part_drawing_model(
        package, _pt0014(package, hole_diameter_mm=20), practice=PROFILE)
    assert model.assumptions == ()
    assert {hole[2] for hole in model.holes} == {20.0}
    assert all(not view.holes_assumed for view in model.views)


def test_a_conflicted_hole_diameter_is_never_defaulted(package):
    part = _pt0014(package, conflicted_fields=("bolt_grade", "hole_diameter_mm"))
    model = build_part_drawing_model(package, part, practice=PROFILE)
    assert model.holes == () and model.assumptions == ()


def test_unlisted_bolt_size_keeps_the_holes_withheld(package):
    model = build_part_drawing_model(
        package, _pt0014(package, bolt_size="M22"), practice=PROFILE)
    assert model.holes == () and model.assumptions == ()


def test_missing_centres_or_count_means_no_assumption_is_recorded(package):
    for field in ("hole_centres_mm", "hole_count"):
        model = build_part_drawing_model(
            package, _pt0014(package, **{field: None}), practice=PROFILE)
        assert model.holes == () and model.assumptions == (), field


def test_a_profile_without_r1_applies_nothing(package):
    off = dp.PracticeProfile("off", frozenset())
    model = build_part_drawing_model(package, _pt0014(package), practice=off)
    assert model.holes == () and model.assumptions == ()


def test_the_anchor_grade_conflict_stays_blocked_and_visible(package):
    model = build_part_drawing_model(package, _pt0014(package), practice=PROFILE)
    fastener = next(c for c in model.callouts if c.kind == "FASTENER")
    assert fastener.classification == "CONFLICTED"
    assert "GRADE CONFLICTED" in fastener.text
    assert "ASSUMED (R1)" in fastener.text
    assert "bolt_grade" in model.conflicted_fields
    assert any(c.kind == "CONFLICT" for c in model.callouts)
    assert any(q.code == "QA_CONFLICTED_FIELD_NOT_RESOLVED" for q in model.qa)


def test_the_sheet_is_still_not_for_fabrication_while_other_fields_are_open(package):
    model = build_part_drawing_model(package, _pt0014(package), practice=PROFILE)
    assert model.review_banner is True
    assert "material_grade" in " ".join(model.blockers)
    assert any(q.code == "QA_MISSING_MATERIAL" for q in model.qa)
    assert any(q.code == "QA_MISSING_APPROVAL" for q in model.qa)


def test_build_is_deterministic(package):
    part = _pt0014(package)
    first = build_part_drawing_model(package, part, practice=PROFILE).as_mapping()
    second = build_part_drawing_model(package, part, practice=PROFILE).as_mapping()
    assert first == second


# --------------------------------------------------------------------------- the PDF itself
def test_rendered_sheet_shows_the_assumption_and_keeps_the_review_banner(package, tmp_path):
    model = build_part_drawing_model(package, _pt0014(package), practice=PROFILE)
    path = render_part_drawing(
        model, tmp_path / "SS-PT-0014-pilot.pdf", package=package, issue_date=DATE)
    text = "\n".join(page.extract_text() for page in PdfReader(str(path)).pages)
    compact = " ".join(text.split())
    assert "DIAMETER ASSUMED, CENTRES PRINTED" in compact
    assert "ASSUMED (R1)" in compact
    assert "CONFIRM AT ENGINEER APPROVAL" in compact
    assert "NOT FOR FABRICATION" in compact
    assert REVIEW_BANNER.split("—")[0].strip() in compact
