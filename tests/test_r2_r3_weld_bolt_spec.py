"""R2 (6 mm continuous fillet where a fillet weld prints no size) and R3 (8.8 bolts described as HS to AS 1252)."""
from app.cad_engine import detailer_practice as dp
from app.cad_engine import shop_connection_schedules as sc
from tests.test_real_world_m8_package_model_integration import _build_real

P = dp.R1_R2_R3_R4_R9_PROFILE


def test_r2_assumes_6mm_for_unsized_fillet_and_flags_it():
    a = dp.assume_weld_size(weld_type="fillet", printed_size_mm=None, profile=P)
    assert a.value == 6.0 and a.rule_id == "R2" and a.status == dp.STATUS_ASSUMED
    assert dp.assume_weld_size(weld_type="Fillet weld all round (FWAR)", printed_size_mm=None, profile=P).value == 6.0


def test_r2_never_over_printed_conflicted_or_other_weld_types():
    assert dp.assume_weld_size(weld_type="fillet", printed_size_mm=8, profile=P) is None
    assert dp.assume_weld_size(weld_type="fillet", printed_size_mm=None, conflicted_fields=("size_mm",), profile=P) is None
    for t in ("plug weld", "butt", "CJP", None, "", 6):
        assert dp.assume_weld_size(weld_type=t, printed_size_mm=None, profile=P) is None


def test_r2_off_without_profile_or_without_r2():
    for prof in (None, dp.PILOT_PROFILE, dp.R1_R4_PROFILE, dp.R1_R4_R9_PROFILE):
        assert dp.assume_weld_size(weld_type="fillet", printed_size_mm=None, profile=prof) is None


def test_r3_describes_88_grades_only():
    for g in ("8.8", "8.8/S", " 8.8/S ", "8.8S"):
        n = dp.bolt_specification_note(grade=g, profile=P)
        assert n is not None and n.basis == dp.R3_BOLT_DESCRIPTION and n.rule_id == "R3"
    for g in ("4.6/S", "HD", "", None, "8.8/X", "10.9"):
        assert dp.bolt_specification_note(grade=g, profile=P) is None
    assert dp.bolt_specification_note(grade="8.8", profile=dp.R1_R4_PROFILE) is None


def test_rules_registered_unreviewed():
    for rid in ("R2", "R3"):
        assert dp.RULES[rid].reviewed is False


def test_weld_schedule_unchanged_without_r2_and_assumes_only_the_fillet_with_r2():
    pk = _build_real()
    base = sc.build_weld_rows(pk)
    assert all("ASSUMED" not in r["size"] for r in base)
    rows = sc.build_weld_rows(pk, P)
    by = {r["connection_id"]: r for r in rows}
    assert by["SS-CX-0013"]["size"] == "6"          # printed stays printed
    assert by["SS-CX-0004"]["size"] == "NOT ESTABLISHED"  # plug weld never defaulted


def test_bolt_schedule_adds_r3_remark_only_on_88_rows_and_only_with_profile():
    pk = _build_real()
    plain = sc.build_bolt_rows(pk, dp.R1_R4_PROFILE)
    assert not any("(R3)" in r["remarks"] for r in plain)
    rows = sc.build_bolt_rows(pk, P)
    for r in rows:
        g = r["grade"]
        is88 = g.startswith("8.8")
        assert ("(R3)" in r["remarks"]) == is88, (r["connection_id"], g)
    assert any(r["grade"].startswith("4.6") and "(R3)" not in r["remarks"] for r in rows)
