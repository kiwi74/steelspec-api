"""Compact UB/UC designations state a NOMINAL depth: accepted within 5%, refused beyond; the PFC two-dimension form stays exact (Chad, 9 Nov 2026)."""
import pytest

from app.engineering_data.section_property_intake import (
    COMPACT_DEPTH_TOLERANCE_FRACTION, admit_section_properties)

SRC = "InfraBuild Hot Rolled and Structural Steel Products, 9th edition (2019), per AS/NZS 3679.1"


def _rec(des, fam, d, b, tf, tw, m):
    return {"designation": des, "family": fam, "depth_mm": d, "flange_width_mm": b,
            "flange_thickness_mm": tf, "web_thickness_mm": tw, "unit_weight_kg_per_m": m,
            "provenance": {"catalogue_or_record": SRC, "source_reference": "https://example.test/cat.pdf",
                           "source_page": 10, "approval_status": "AUTHORITATIVE_CATALOGUE",
                           "value_sources": {k: "CATALOGUE_STATED" for k in (
                               "depth_mm", "flange_width_mm", "flange_thickness_mm",
                               "web_thickness_mm", "unit_weight_kg_per_m")},
                           "notes": "published reference data"}}


def test_tolerance_is_five_percent():
    assert COMPACT_DEPTH_TOLERANCE_FRACTION == 0.05


@pytest.mark.parametrize("des,fam,d,b,tf,tw,m", [
    ("150UB18.0", "UB", 155.0, 75.0, 9.5, 6.0, 18.0),     # 3.3% over nominal
    ("200UB29.8", "UB", 207.0, 134.0, 9.6, 6.3, 29.8),    # 3.5%
    ("250UB31.4", "UB", 252.0, 146.0, 8.6, 6.1, 31.4),    # 0.8%
    ("250UC72.9", "UC", 254.0, 254.0, 14.2, 8.6, 72.9),   # 1.6%
])
def test_published_nominal_depths_are_accepted(des, fam, d, b, tf, tw, m):
    a = admit_section_properties(_rec(des, fam, d, b, tf, tw, m))
    assert a.status == "ACCEPTED", (a.missing, a.contradictions)


def test_depth_beyond_five_percent_is_refused_and_says_why():
    a = admit_section_properties(_rec("150UB18.0", "UB", 160.0, 75.0, 9.5, 6.0, 18.0))  # 6.7%
    assert a.status == "REJECTED"
    assert any("nominal" in c and "5%" in c for c in a.contradictions)


def test_the_boundary_is_inclusive_and_just_past_it_is_refused():
    ok = admit_section_properties(_rec("200UB29.8", "UB", 210.0, 134.0, 9.6, 6.3, 29.8))   # exactly 5%
    assert ok.status == "ACCEPTED"
    bad = admit_section_properties(_rec("200UB29.8", "UB", 210.5, 134.0, 9.6, 6.3, 29.8))
    assert bad.status == "REJECTED"


def test_depth_below_nominal_by_more_than_five_percent_is_also_refused():
    assert admit_section_properties(_rec("200UB29.8", "UB", 189.0, 134.0, 9.6, 6.3, 29.8)).status == "REJECTED"


def test_pfc_two_dimension_form_is_still_exact():
    good = admit_section_properties(_rec("230X75PFC", "PFC", 230.0, 75.0, 12.0, 6.5, 25.1))
    assert good.status == "ACCEPTED"
    bad = admit_section_properties(_rec("230X75PFC", "PFC", 232.0, 75.0, 12.0, 6.5, 25.1))
    assert bad.status == "REJECTED" and any("contradicts designation" in c for c in bad.contradictions)


def test_flange_width_for_two_dimension_form_still_exact():
    bad = admit_section_properties(_rec("250X90PFC", "PFC", 250.0, 91.0, 15.0, 8.0, 35.5))
    assert bad.status == "REJECTED"
