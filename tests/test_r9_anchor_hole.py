"""R9: chemical-anchor plate hole = nominal + 4 mm (Blair, 9 Nov 2026). Assumed, flagged, never over a printed or conflicted value."""
from app.cad_engine import detailer_practice as dp

P = dp.R1_R4_R9_PROFILE


def test_m16_anchor_gets_20_and_is_flagged():
    a = dp.assume_anchor_hole_diameter(anchor_size="M16", printed_diameter_mm=None, profile=P)
    assert a is not None and a.value == 20.0 and a.unit == "mm"
    assert a.rule_id == "R9" and a.status == dp.STATUS_ASSUMED
    assert "CONFIRM AT ENGINEER APPROVAL" in a.drawing_text()


def test_other_sizes_follow_nominal_plus_four():
    for size, want in (("M12", 16), ("M20", 24), ("M24", 28), ("M30", 34), (" m16 ", 20)):
        assert dp.assume_anchor_hole_diameter(
            anchor_size=size, printed_diameter_mm=None, profile=P).value == want


def test_no_profile_or_profile_without_r9_assumes_nothing():
    assert dp.assume_anchor_hole_diameter(anchor_size="M16", printed_diameter_mm=None, profile=None) is None
    for prof in (dp.PILOT_PROFILE, dp.R1_R4_PROFILE):
        assert dp.assume_anchor_hole_diameter(anchor_size="M16", printed_diameter_mm=None, profile=prof) is None


def test_printed_diameter_wins():
    assert dp.assume_anchor_hole_diameter(anchor_size="M16", printed_diameter_mm=22, profile=P) is None


def test_conflicted_diameter_never_defaulted():
    assert dp.assume_anchor_hole_diameter(
        anchor_size="M16", printed_diameter_mm=None, conflicted_fields=("hole_diameter_mm",), profile=P) is None


def test_missing_or_unparseable_size_assumes_nothing():
    for size in (None, "", "HD", 16, "5/8 in"):
        assert dp.assume_anchor_hole_diameter(anchor_size=size, printed_diameter_mm=None, profile=P) is None


def test_r9_registered_unreviewed_and_r1_unchanged():
    assert dp.RULES["R9"].reviewed is False
    assert dp.assume_hole_diameter(bolt_size="M16", printed_diameter_mm=None, profile=P).value == 18.0
    assert dp.assume_bolt_grade(printed_grade=None, profile=P).value == 8.8
