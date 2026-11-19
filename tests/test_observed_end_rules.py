"""Victoria-observed end rules: nothing applies unconfirmed; confirmed rules reproduce the Victoria closures."""
import pytest

from app.cad_engine import end_connection_deductions as ed
from app.cad_engine import observed_end_rules as orr

CONFIRM = {"confirmed_by": "Blair Ashton", "confirmed_on": "2026-11-20"}
V1 = {"V1_BOLTED_WEB_SETBACK": CONFIRM}
V12 = {"V1_BOLTED_WEB_SETBACK": CONFIRM, "V2_NARROW_SUPPORT_WEB_CUT": CONFIRM}

SEAT = dict(kind=orr.MASONRY_SEAT, seat_mm=150.0, seat_source="Victoria E-27 implied, unconfirmed")


def bolted(section="310UC118", detail=""):
    return orr.ObservedEnd(kind=orr.BOLTED_TO_WEB, supporting_section=section, detail=detail)


def test_unconfirmed_rules_establish_nothing():
    r = orr.observed_cut_length(reference_span_mm=6880, span_status="SCALED_UNCONFIRMED",
                                start=bolted(), end=bolted())
    assert r.length_mm is None and r.status == "NOT_ESTABLISHED"
    assert "V1_BOLTED_WEB_SETBACK NOT CONFIRMED" in r.reason
    assert "Part F question 1" in r.reason


def test_every_rule_starts_unreviewed_and_names_its_checklist_question():
    for rule_id, rule in orr.OBSERVED_RULES.items():
        assert rule["reviewed"] is False, rule_id
        assert "Part F" in rule["checklist"], rule_id


def test_m040_closure_both_ends_bolted():
    # Victoria M040 (B7 310UC137): web-to-web span 6,879.6 between the two B8 310UC118s,
    # shop cut length 6,720.  Finding 10: predicted 6,720, actual 6,720.
    r = orr.observed_cut_length(reference_span_mm=6879.6, span_status="SCALED_UNCONFIRMED",
                                start=bolted(detail="E-20"), end=bolted(), confirmations=V1)
    assert r.status == "SCALED_UNCONFIRMED"
    assert abs(r.length_mm - 6720) < 1
    assert "-80" in r.arithmetic and "E-20" in r.arithmetic
    assert any("Blair Ashton" in s for s in r.sources)


def test_m029_closure_bolted_plus_seat():
    # Victoria M029 (B9 310UC118): supporting web (B18) to pocket face 6,671; seat ~150;
    # shop cut 6,732.  Finding 9/10: predicted 6,741, within read granularity.
    r = orr.observed_cut_length(reference_span_mm=6671, span_status="SCALED_UNCONFIRMED",
                                start=bolted(detail="E-25"),
                                end=orr.ObservedEnd(**SEAT), confirmations=V1)
    assert r.status == "SCALED_UNCONFIRMED"
    assert abs(r.length_mm - 6732) < 15  # footprint-read granularity
    assert "+150" in r.arithmetic


def test_narrow_support_needs_its_own_confirmation():
    # M022's E-18 end lands on a 200UC46: V1 alone must NOT silently apply 80 there.
    r = orr.observed_cut_length(reference_span_mm=6500, span_status="SCALED_UNCONFIRMED",
                                start=bolted("310UC137"), end=bolted("200UC46"), confirmations=V1)
    assert r.length_mm is None
    assert "V2_NARROW_SUPPORT_WEB_CUT NOT CONFIRMED" in r.reason
    r2 = orr.observed_cut_length(reference_span_mm=6500, span_status="SCALED_UNCONFIRMED",
                                 start=bolted("310UC137"), end=bolted("200UC46"), confirmations=V12)
    assert r2.length_mm == pytest.approx(6500 - 80 - 0)


def test_seat_needs_value_and_source():
    no_source = orr.ObservedEnd(kind=orr.MASONRY_SEAT, seat_mm=150.0)
    r = orr.observed_cut_length(reference_span_mm=6000, span_status="SCALED_UNCONFIRMED",
                                start=orr.ObservedEnd(**SEAT), end=no_source, confirmations=V1)
    assert r.length_mm is None and "SEAT LENGTH NOT ESTABLISHED" in r.reason


def test_never_fact_even_from_a_fact_span():
    r = orr.observed_cut_length(reference_span_mm=6879.6, span_status="FACT",
                                start=bolted(), end=bolted(), confirmations=V1)
    assert r.status == "SCALED_UNCONFIRMED"


def test_bad_span_and_conflict():
    assert orr.observed_cut_length(reference_span_mm=None, span_status="FACT",
                                   start=bolted(), end=bolted(), confirmations=V1).status == "NOT_ESTABLISHED"
    r = orr.observed_cut_length(reference_span_mm=100, span_status="FACT",
                                start=bolted(), end=bolted(), confirmations=V1)
    assert r.status == "CONFLICTED" and r.length_mm is None


def test_draft_table_loads_and_keeps_masonry_open():
    table = ed.table_from_mapping(orr.draft_table_mapping())
    entry = table.get("STEEL_BEAM_WEB_CLEAT")
    assert entry is not None and entry.deduction_mm == 80.0
    assert "UNCONFIRMED" in entry.source
    assert table.get("BLOCK_WALL") is None  # per detail, never one default number


def test_blair_17_nov_answer_is_recorded_and_no_rule_is_confirmed():
    """Blair said these are not rules: follow the printed detail. Nothing may become reviewed."""
    assert "printed on the MDS plans" in orr.BLAIR_17_NOV
    for rule_id, rule in orr.OBSERVED_RULES.items():
        assert rule["blair_answer"].startswith("Blair 17 Nov 2026"), rule_id
        assert rule["reviewed"] is False, rule_id


def test_blair_19_nov_plans_over_shop_is_recorded():
    """Shop-derived rules never replace a plan measurement; V1 is labelled a shop observation."""
    assert "never replaces or overrides the plans" in orr.BLAIR_19_NOV
    assert "SHOP OBSERVATION ONLY" in orr.OBSERVED_RULES["V1_BOLTED_WEB_SETBACK"]["text"]
    assert "Not a plan value" in orr.OBSERVED_RULES["V1_BOLTED_WEB_SETBACK"]["evidence"]
