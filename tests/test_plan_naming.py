"""Plan names, plate codes and individual numbering: Blair's 16 Nov 2026 rules."""
import pytest

from app.cad_engine import plan_naming as pn


@pytest.mark.parametrize("text,display,code", [
    ("B24", "B24", "b24"), ("rb2", "RB2", "rb2"), (" RB15 ", "RB15", "rb15"), ("b3", "B3", "b3"),
])
def test_plan_names_parse(text, display, code):
    name = pn.parse_plan_name(text)
    assert name.display == display and name.code == code


@pytest.mark.parametrize("text", [
    "M040",     # shop mark
    "GA3000",   # drawing number
    "P018",     # plate mark
    "B024",     # leading zero is ambiguous
    "B0", "B", "24", "B24a", "B 24", "RB-2", "", "  ", None, 24, "C5",
])
def test_non_plan_names_are_refused_not_repaired(text):
    assert pn.parse_plan_name(text) is None


def test_extra_prefix_is_opt_in():
    assert pn.parse_plan_name("C5") is None
    assert pn.parse_plan_name("C5", extra_prefixes=["c"]).display == "C5"


def test_blairs_example_plate_code():
    assert pn.plate_code(1, "RB15") == "p001rb15"
    assert pn.plate_code(12, "b3") == "p012b3"


@pytest.mark.parametrize("bad", [0, 1000, -1, 1.0, "1", True, None])
def test_plate_number_must_be_int_1_to_999(bad):
    with pytest.raises(ValueError):
        pn.plate_code(bad, "B1")


@pytest.mark.parametrize("beam", ["M040", "P018", "GA3000", "", None])
def test_plate_code_refuses_shop_marks(beam):
    with pytest.raises(ValueError):
        pn.plate_code(1, beam)


def test_plate_code_round_trips():
    for number, beam in [(1, "RB15"), (7, "B24"), (999, "RB2")]:
        parsed = pn.parse_plate_code(pn.plate_code(number, beam))
        assert parsed == (number, pn.parse_plan_name(beam))


@pytest.mark.parametrize("code", ["p000rb15", "P001RB15", "p01rb15", "p001m040", "p001", "x001rb15", None])
def test_parse_plate_code_rejects_non_codes(code):
    assert pn.parse_plate_code(code) is None


def test_assign_counts_per_beam_in_supplied_order():
    codes = pn.assign_plate_codes([("RB15", "a"), ("B24", "b"), ("RB15", "c"), ("B24", "d"), ("RB16", "e")])
    assert codes == {"a": "p001rb15", "b": "p001b24", "c": "p002rb15", "d": "p002b24", "e": "p001rb16"}


def test_assign_is_idempotent_for_a_repeated_plate_key():
    codes = pn.assign_plate_codes([("RB15", "a"), ("RB15", "a"), ("RB15", "b")])
    assert codes == {"a": "p001rb15", "b": "p002rb15"}


def test_plate_with_two_owners_is_an_error():
    with pytest.raises(ValueError, match="one owning beam"):
        pn.assign_plate_codes([("RB15", "a"), ("B24", "a")])


def test_individual_numbering_keeps_each_member():
    result = pn.number_individually([
        {"plan_name": "b24", "section": "310UC118"},
        {"plan_name": "RB2", "quantity": 1},
        {"plan_name": "B25", "quantity": None},
    ])
    assert result.complete
    assert [m["plan_name"] for m in result.members] == ["B24", "RB2", "B25"]
    assert result.members[0]["section"] == "310UC118"


def test_n_off_row_is_refused_not_expanded():
    result = pn.number_individually([{"plan_name": "B7", "quantity": 4}])
    assert result.members == () and not result.complete
    assert "B7" in result.issues[0] and "own plan name" in result.issues[0]


def test_unnamed_and_shop_mark_rows_are_refused_with_their_text():
    result = pn.number_individually([{"plan_name": "M040"}, {}, {"plan_name": "B1"}])
    assert [m["plan_name"] for m in result.members] == ["B1"]
    assert "'M040'" in result.issues[0] and "None" in result.issues[1]


def test_duplicate_plan_name_is_flagged_not_merged():
    result = pn.number_individually([{"plan_name": "B9"}, {"plan_name": "b9"}])
    assert len(result.members) == 1
    assert "already appears at row 0" in result.issues[0]


def test_rule_source_and_assumption_are_stated():
    assert "Blair Ashton" in pn.RULE_SOURCE and "16 Nov 2026" in pn.RULE_SOURCE
    assert "CONFIRMED by Blair Ashton, 17 Nov 2026" in pn.PLATE_NUMBERING_ASSUMPTION
    assert "NOT yet answered" in pn.PLATE_NUMBERING_ASSUMPTION


# ---- name_schedule_rows (wired into the draft member schedule) -------------------------------

def test_schedule_names_come_from_plan_name_never_the_mark():
    rows = [{"mark": "M040", "plan_name": "rb15"}, {"mark": "B9"}, {"mark": "x", "plan_name": "GA3000"}]
    n = pn.name_schedule_rows(rows)
    assert n.plan_name_cells == ("RB15", "NOT ESTABLISHED", "NOT A PLAN NAME: GA3000")
    assert len(n.issues) == 2 and not n.complete


def test_plate_codes_count_per_beam_across_rows_and_keep_a_repeated_key():
    rows = [{"plan_name": "RB15", "plate_keys": ["a", "b"]},
            {"plan_name": "RB16", "plate_keys": ["c"]},
            {"plan_name": "RB15", "plate_keys": ["a", "d"]}]
    n = pn.name_schedule_rows(rows)
    assert n.plate_cells == ("p001rb15, p002rb15", "p001rb16", "p001rb15, p003rb15")
    assert n.complete


def test_a_plate_under_two_beams_gets_no_code_and_the_owner_is_marked_open():
    rows = [{"plan_name": "B7", "plate_keys": ["x", "y"]}, {"plan_name": "B8", "plate_keys": ["x"]}]
    n = pn.name_schedule_rows(rows)
    assert n.plate_cells == ("OWNER OPEN (Q3), p001b7", "OWNER OPEN (Q3)")
    assert any("B7 and B8" in i and "Q3" in i for i in n.issues)


def test_plates_without_a_valid_plan_name_are_not_coded():
    n = pn.name_schedule_rows([{"plan_name": None, "plate_keys": ["p"]}])
    assert n.plate_cells == ("NO CODE: NO PLAN NAME",)
    assert any("cannot be coded" in i for i in n.issues)
