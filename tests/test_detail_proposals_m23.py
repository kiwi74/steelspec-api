"""M2.3 item 6: hole and weld PROPOSALS from one printed plan detail.

Light harness: duck-typed details, so no database, Storage or network.  A proposal is never a
fact and never reaches a drawing without a named, dated confirmation.
"""
from __future__ import annotations

import os
from types import SimpleNamespace

os.environ.setdefault("SUPABASE_URL", "https://m23-proposals.test.supabase.co")
os.environ.setdefault(
    "SUPABASE_SERVICE_ROLE_KEY", "m23-proposals-placeholder-not-a-credential")

import pytest  # noqa: E402

from app.cad_engine import detail_proposals as dp  # noqa: E402
from app.cad_engine import hole_schedule as hs  # noqa: E402
from app.cad_engine import weld_symbols as ws  # noqa: E402
from app.cad_engine.plate_hole_detail import PlateHoleDetail  # noqa: E402

PART = "SS-PT-9001"


def _item(kind, text, value=None):
    return SimpleNamespace(kind=kind, text=text, value=value)


def _detail(items=None, *, sheet="A-16", detail_id="E-30", title="PLATE DETAIL", page_index=2):
    if items is None:
        items = [_item("note", "4/Ø22 HOLES"), _item("dimension", "85 170 85", [85, 170, 85]),
                 _item("dimension", "45 90 45", [45, 90, 45]),
                 _item("bolt", "2/M16 chemset", {"count": 2, "size": "M16"})]
    return SimpleNamespace(detail_id=detail_id, sheet=sheet, title=title, page_index=page_index,
                           items=items)


def _holes(detail=None, **over):
    kw = dict(hole_note_item=0, length_chain_item=1, width_chain_item=2)
    kw.update(over)
    return dp.propose_hole_detail(detail or _detail(), PART, **kw)


def _reasons(result):
    assert isinstance(result, dp.Refusal), result
    return " | ".join(result.reasons)


# ---- hole proposals ---------------------------------------------------------------------

def test_a_printed_count_diameter_and_two_chains_make_a_proposal():
    p = _holes()
    assert isinstance(p, dp.HoleProposal) and p.status == dp.STATUS_PROPOSED
    d = p.detail
    assert (d.quantity, d.diameter_mm) == (4, 22.0)
    assert d.chain_along_length_mm == (85.0, 170.0, 85.0)
    assert d.chain_along_width_mm == (45.0, 90.0, 45.0)
    assert d.source_drawing == "A-16" and d.source_page is None
    assert "E-30" in d.source_note and "PDF PAGE 3" in d.source_note
    assert '"4/Ø22 HOLES"' in d.source_note and "ASSIGNED BY THE PERSON" in d.source_note
    assert d.datum_origin is None and d.competing_dimensions_mm == ()


@pytest.mark.parametrize("text,count,diameter", [
    ("4/Ø22", 4, 22.0), ("4 x Ø22", 4, 22.0), ("6X⌀20.5 HOLES", 6, 20.5),
    ("4 HOLES Ø22", 4, 22.0), ("4 holes 22 dia", 4, 22.0), ("4 NO. HOLES 24mm DIA", 4, 24.0),
])
def test_count_and_diameter_are_read_only_from_their_printed_forms(text, count, diameter):
    d = _holes(_detail([_item("note", text)] + _detail().items[1:3])).detail
    assert (d.quantity, d.diameter_mm) == (count, diameter)


@pytest.mark.parametrize("text,fragment", [
    ("2/M16 chemset through 6mm endplate", "HOLE COUNT NOT PRINTED"),
    ("4 HOLES", "HOLE DIAMETER NOT PRINTED"),
    ("Ø22", "HOLE COUNT NOT PRINTED"),
    ("Ø22 HOLES", "HOLE COUNT NOT PRINTED"),
    ("22 mm dia HOLES", "HOLE COUNT NOT PRINTED"),
    ("2/M16 BOLTS", "HOLE COUNT NOT PRINTED"),
    ("0/Ø22", "HOLE COUNT NOT PRINTED"),
    ("4/Ø0", "HOLE DIAMETER NOT PRINTED"),
    ("4 HOLES 6 HOLES Ø22", "MORE THAN ONE HOLE COUNT"),
    ("4/Ø22 AND 4/Ø26", "MORE THAN ONE HOLE DIAMETER"),
])
def test_a_note_without_a_printed_count_and_diameter_is_refused(text, fragment):
    items = [_item("note", text)] + _detail().items[1:3]
    assert fragment in _reasons(_holes(_detail(items)))


def test_a_bolt_count_is_never_a_hole_count_and_r1_is_never_used():
    items = [_item("bolt", "2/M16", {"count": 2, "size": "M16"})] + _detail().items[1:3]
    r = _reasons(_holes(_detail(items)))
    assert "IS NOT A NOTE ITEM" in r
    both = _reasons(_holes(_detail([_item("note", "2/M16")] + _detail().items[1:3])))
    assert "HOLE COUNT NOT PRINTED" in both and "HOLE DIAMETER NOT PRINTED" in both
    assert "STANDARD HOLE TABLE" in both


def test_every_reason_is_listed_not_only_the_first():
    r = _reasons(_holes(_detail([_item("note", "x"), _item("note", "y"), _item("note", "z")])))
    assert r.count("IS NOT A DIMENSION ITEM") == 2
    assert "HOLE COUNT NOT PRINTED" in r and "HOLE DIAMETER NOT PRINTED" in r


@pytest.mark.parametrize("index", [-1, 4, 99, True, None, "1", 1.0])
def test_an_item_that_is_not_in_the_detail_is_refused(index):
    assert "NO SUCH ITEM" in _reasons(_holes(length_chain_item=index))


def test_the_two_chains_must_be_two_items():
    assert "THE SAME ITEM" in _reasons(_holes(width_chain_item=1))


@pytest.mark.parametrize("value", [None, [], [85, 0, 85], [85, -1], [True, 85], ["85"], 85, [85.0, float("nan")]])
def test_a_chain_must_be_positive_printed_numbers(value):
    items = _detail().items[:]
    items[1] = _item("dimension", "85 170 85", value)
    assert "NOT A CHAIN OF POSITIVE PRINTED DIMENSIONS" in _reasons(_holes(_detail(items)))


@pytest.mark.parametrize("sheet", [None, "", "  "])
def test_a_detail_without_a_sheet_has_no_source_drawing(sheet):
    assert "NO SOURCE DRAWING" in _reasons(_holes(_detail(sheet=sheet)))


@pytest.mark.parametrize("part", [None, "", "  ", 5])
def test_a_part_must_be_named(part):
    r = dp.propose_hole_detail(_detail(), part, hole_note_item=0, length_chain_item=1,
                               width_chain_item=2)
    assert "NO PART NAMED" in _reasons(r)


def test_the_chains_are_used_exactly_as_printed_never_completed_or_reordered():
    items = _detail().items[:]
    items[1] = _item("dimension", "30 40", [30, 40])
    d = _holes(_detail(items)).detail
    assert d.chain_along_length_mm == (30.0, 40.0)


# ---- confirmation gate ------------------------------------------------------------------

def test_supply_needs_a_named_person_and_an_iso_date():
    s = _holes().supply("  Blair Ashton ", "2026-11-23")
    assert isinstance(s, hs.SuppliedHoleDetail)
    assert (s.confirmed_by, s.confirmed_on) == ("Blair Ashton", "2026-11-23")
    assert isinstance(s.detail, PlateHoleDetail)


@pytest.mark.parametrize("by,on", [
    (None, "2026-11-23"), ("", "2026-11-23"), ("  ", "2026-11-23"), (5, "2026-11-23"),
    ("Blair", None), ("Blair", ""), ("Blair", "23 Nov"), ("Blair", "2026-13-40"), ("Blair", 20261123),
])
def test_supply_refuses_without_a_name_and_a_real_date(by, on):
    with pytest.raises(ValueError, match="NAMED CONFIRMER"):
        _holes().supply(by, on)


def test_a_proposal_has_no_path_to_a_supplied_detail_without_confirming():
    p = _holes()
    assert not any(hasattr(p, name) for name in ("as_supplied", "to_supplied", "unconfirmed"))
    assert not isinstance(p, hs.SuppliedHoleDetail)


def test_supplied_details_lists_the_unconfirmed():
    a, b = _holes(), dp.propose_hole_detail(_detail(), "SS-PT-9002", hole_note_item=0,
                                            length_chain_item=1, width_chain_item=2)
    supplied, unconfirmed = dp.supplied_details(
        [a, b], {PART: ("Blair", "2026-11-23"), "SS-PT-9002": ("Blair", "")})
    assert list(supplied) == [PART] and unconfirmed == ("SS-PT-9002",)
    supplied, unconfirmed = dp.supplied_details([a, b], {})
    assert supplied == {} and set(unconfirmed) == {PART, "SS-PT-9002"}
    assert dp.supplied_details([a], {PART: None})[1] == (PART,)


def test_a_confirmed_proposal_places_holes_only_through_the_existing_checks():
    part = SimpleNamespace(
        part_id=PART, detail_reference="25/S101", outline_length_mm=340, outline_width_mm=180,
        hole_count=None, hole_diameter_mm=None, hole_centres_mm=None, bolt_size=None,
        bolt_quantity=None, conflicted_fields=())
    supplied, _ = dp.supplied_details([_holes()], {PART: ("Blair Ashton", "2026-11-23")})
    row = hs.build_hole_rows(SimpleNamespace(parts=(part,)), supplied)[0]
    assert row["status"] == hs.STATUS_PLACED and len(row["centres"]) == 4
    assert "CONFIRMED BY Blair Ashton 2026-11-23" in row["confirmation"]
    assert "NOT VERIFIED" in row["confirmation"].upper() or "AUTHORITY" in row["confirmation"].upper()
    wrong = SimpleNamespace(**{**vars(part), "outline_length_mm": 500})
    row = hs.build_hole_rows(SimpleNamespace(parts=(wrong,)), supplied)[0]
    assert row["status"] == hs.STATUS_NOT_PLACED and row["centres"] in ((), [], None)


# ---- weld proposals ---------------------------------------------------------------------

def _weld_detail(text="8 FILLET WELD ARROW SIDE", extra=()):
    return _detail([_item("note", text), _item("note", "WEB TO FLANGE"),
                    _item("dimension", "150", [150]), *extra])


def _weld(detail=None, **over):
    kw = dict(weld_note_item=0)
    kw.update(over)
    return dp.propose_weld_record(detail or _weld_detail(), **kw)


def test_a_printed_fillet_size_and_side_make_a_proposal():
    p = _weld()
    assert isinstance(p, dp.WeldProposal) and p.status == dp.STATUS_PROPOSED
    assert (p.weld_type, p.size_mm, p.side, p.location, p.length_mm) == ("fillet", 8.0, "ARROW", None, None)
    assert p.printed == ("8 FILLET WELD ARROW SIDE",) and "A-16" in p.source and "E-30" in p.source


@pytest.mark.parametrize("text,size", [
    ("6 FW", 6.0), ("6mm FW", 6.0), ("6 mm fillet", 6.0), ("8 CFW", 8.0), ("6.5 CONTINUOUS FILLET", 6.5),
])
def test_size_is_read_only_beside_a_fillet_word(text, size):
    assert _weld(_weld_detail(text)).size_mm == size


@pytest.mark.parametrize("text", [
    "WELD ALL ROUND", "6 BUTT", "6", "FILLET WELD", "M16 BOLTS", "0 FW", "6 FW 8 FW",
])
def test_a_note_without_exactly_one_printed_fillet_size_is_refused(text):
    assert isinstance(_weld(_weld_detail(text)), dp.Refusal)


@pytest.mark.parametrize("text,side", [
    ("8 FW ARROW SIDE", "ARROW"), ("8 FW other side", "OTHER"), ("8 FW BOTH SIDES", "BOTH"),
    ("8 FW", None), ("8 FW ARROW SIDE OTHER SIDE", None), ("8 FW NEAR SIDE", None),
])
def test_a_side_is_read_only_from_its_printed_words(text, side):
    assert _weld(_weld_detail(text)).side == side


def test_location_and_length_are_kept_only_when_printed_in_the_detail():
    p = _weld(location="web to flange", length_mm=150)
    assert p.location == "web to flange" and p.length_mm == 150.0
    r = _reasons(_weld(location="flange to column", length_mm=200))
    assert "LOCATION IS NOT PRINTED" in r and "LENGTH IS NOT A POSITIVE NUMBER PRINTED" in r


@pytest.mark.parametrize("length", [0, -150, True, "150", float("nan"), 15, 1500])
def test_a_length_must_be_a_printed_positive_number(length):
    assert "LENGTH IS NOT A POSITIVE NUMBER PRINTED" in _reasons(_weld(length_mm=length))


@pytest.mark.parametrize("location", ["", "  ", "web", "WEB TO FLANGES"])
def test_a_partial_blank_or_padded_location_is_not_accepted_unless_printed(location):
    r = _weld(location=location)
    if location.strip().upper() in ("WEB",):
        assert r.location == "web"          # "WEB" is a word printed in the detail's text
    else:
        assert "LOCATION IS NOT PRINTED" in _reasons(r)


def test_weld_note_must_be_a_note_item_in_the_detail():
    assert "NO SUCH ITEM" in _reasons(_weld(weld_note_item=9))
    assert "IS NOT A NOTE ITEM" in _reasons(_weld(weld_note_item=2))
    assert "NO SOURCE DRAWING" in _reasons(_weld(_weld_detail().__class__(**{**vars(_weld_detail()), "sheet": None})))


def test_record_needs_a_named_person_and_an_iso_date():
    r = _weld(location="web to flange", length_mm=150).record(" Blair ", "2026-11-23")
    assert r["type"] == "fillet" and r["size_mm"] == 8.0 and r["side"] == "ARROW"
    assert r["location"] == "web to flange" and r["length_mm"] == 150.0
    assert r["verbatim"] == "8 FILLET WELD ARROW SIDE" and r["confirmed_by"] == "Blair"
    assert r["confirmed_on"] == "2026-11-23" and "E-30" in r["source"]
    for by, on in [(None, "2026-11-23"), ("", "2026-11-23"), ("Blair", None), ("Blair", "yesterday")]:
        with pytest.raises(ValueError, match="NAMED CONFIRMER"):
            _weld().record(by, on)


def test_unprinted_side_location_and_length_stay_out_of_the_record():
    r = _weld(_weld_detail("8 FW")).record("Blair", "2026-11-23")
    assert not {"side", "location", "length_mm"} & set(r)


def test_a_record_with_everything_printed_draws_a_symbol_and_one_without_does_not():
    full = _weld(location="web to flange", length_mm=150).record("Blair", "2026-11-23")
    assert ws.symbol_refusals(ws.weld_facts(full)) == ()
    partial = _weld(_weld_detail("8 FW")).record("Blair", "2026-11-23")
    refusals = " ".join(ws.symbol_refusals(ws.weld_facts(partial)))
    assert "SIDE" in refusals.upper() and "LOCATION" in refusals.upper()


def test_true_is_not_a_length_even_when_a_one_is_printed():
    detail = _weld_detail(extra=[_item("dimension", "1", [1])])
    assert "LENGTH IS NOT A POSITIVE NUMBER PRINTED" in _reasons(_weld(detail, length_mm=True))
    assert _weld(detail, length_mm=1).length_mm == 1.0
