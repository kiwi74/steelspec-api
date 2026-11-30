"""M2.1 T1.2 / T1.3: canonical drawing identities, aliases and cross-reference checks."""
from __future__ import annotations

import pytest

from app.cad_engine.drawing_identity import (
    CLASS_CODES,
    SCHEME_STATUS,
    SCHEME_VERSION,
    CrossReference,
    IdentityError,
    IdentityRegister,
    UnknownDrawing,
    check_cross_references,
)


def _register() -> IdentityRegister:
    r = IdentityRegister()
    r.assign("COV", "package-cover", ["SS-COV-001"])
    r.assign("MBR", "run:B24", ["SS-MBR-B24"])
    r.assign("MBR", "run:B25", ["SS-MBR-B25"])
    r.assign("ASM", "detail:38", ["SS-ASM-D38"])
    r.assign("PLT", "part:abc", ["SS-DWG-P-1A2B3C4D"])
    r.assign("CON", "conn:x1", ["SS-DWG-X-0F0F0F0F"])
    return r


# ----------------------------------------------------------------------- assignment
def test_numbers_are_class_and_three_digit_sequence_in_assignment_order():
    r = _register()
    assert r.resolve("SS-MBR-B24").canonical_id == "SS-MBR-001"
    assert r.resolve("SS-MBR-B25").canonical_id == "SS-MBR-002"
    assert r.resolve("SS-ASM-D38").canonical_id == "SS-ASM-001"
    assert r.resolve("SS-DWG-P-1A2B3C4D").canonical_id == "SS-PLT-001"
    assert r.resolve("SS-DWG-X-0F0F0F0F").canonical_id == "SS-CON-001"


def test_same_subject_gets_the_same_number_back_and_nothing_is_renumbered():
    r = _register()
    again = r.assign("MBR", "run:B24")
    assert again.canonical_id == "SS-MBR-001"
    new = r.assign("MBR", "run:B26", ["SS-MBR-B26"])
    assert new.canonical_id == "SS-MBR-003"
    assert r.resolve("SS-MBR-B25").canonical_id == "SS-MBR-002"
    assert len(r) == 7


def test_revision_is_not_part_of_the_number_a_later_alias_is_added_to_the_same_drawing():
    r = _register()
    same = r.assign("MBR", "run:B24", ["SS-MBR-B24-RevB"])
    assert same.canonical_id == "SS-MBR-001"
    assert r.resolve("SS-MBR-B24-RevB").canonical_id == "SS-MBR-001"
    assert r.resolve("SS-MBR-B24").canonical_id == "SS-MBR-001"
    assert "REV" not in same.canonical_id.upper().replace("SS-", "")


def test_a_front_sheet_alias_equal_to_its_canonical_number_is_allowed_once():
    r = _register()
    cover = r.resolve("SS-COV-001")
    assert cover.canonical_id == "SS-COV-001"
    assert cover.legacy_aliases == ()


@pytest.mark.parametrize("bad", ["", " ", "XYZ", "ga", "SS-GA", "SCH", None])
def test_unknown_class_is_refused(bad):
    with pytest.raises(IdentityError):
        IdentityRegister().assign(bad, "subject")


@pytest.mark.parametrize("subject", ["", "   ", None])
def test_a_number_is_never_assigned_to_nothing(subject):
    with pytest.raises(IdentityError):
        IdentityRegister().assign("MBR", subject)


def test_a_subject_cannot_sit_in_two_classes():
    r = IdentityRegister()
    r.assign("MBR", "same-thing")
    with pytest.raises(IdentityError):
        r.assign("PLT", "same-thing")


def test_an_alias_belongs_to_one_drawing():
    r = _register()
    with pytest.raises(IdentityError):
        r.assign("MBR", "run:B30", ["SS-MBR-B24"])
    with pytest.raises(IdentityError):
        r.assign("MBR", "run:B24", ["SS-MBR-B25"])


def test_an_alias_may_not_equal_another_drawings_canonical_number():
    r = _register()
    with pytest.raises(IdentityError):
        r.assign("MBR", "run:B31", ["SS-MBR-001"])


def test_a_new_canonical_number_skips_numbers_held_as_another_drawings_alias():
    r = IdentityRegister()
    r.assign("PLT", "other", ["SS-MBR-002"])    # someone else's alias occupies a future number
    assert r.assign("MBR", "first").canonical_id == "SS-MBR-001"
    assert r.assign("MBR", "second").canonical_id == "SS-MBR-003"   # 002 is not taken
    assert r.resolve("SS-MBR-002").canonical_id == "SS-PLT-001"


def test_a_drawing_keeps_a_number_already_in_canonical_form_for_its_own_class():
    r = IdentityRegister()
    kept = r.assign("SCH-C", "conn-schedule", ["SS-SCH-C-001"])
    assert kept.canonical_id == "SS-SCH-C-001" and kept.legacy_aliases == ()
    moved = r.assign("SCH-M", "run-schedule", ["SS-SCH-M-002"])
    assert moved.canonical_id == "SS-SCH-M-002"
    assert r.assign("SCH-M", "another").canonical_id == "SS-SCH-M-003"
    # a number in another class's canonical form is just an alias
    other = r.assign("PLT", "plate", ["SS-MBR-007"])
    assert other.canonical_id == "SS-PLT-001"


def test_a_canonical_form_alias_held_by_someone_else_is_refused():
    r = IdentityRegister()
    r.assign("MBR", "first", ["SS-MBR-001"])
    with pytest.raises(IdentityError):
        r.assign("MBR", "second", ["SS-MBR-001"])


def test_blank_alias_refused():
    with pytest.raises(IdentityError):
        IdentityRegister().assign("MBR", "x", ["  "])


# ----------------------------------------------------------------------- lookup
def test_unknown_number_resolves_to_nothing():
    r = _register()
    with pytest.raises(UnknownDrawing):
        r.resolve("SS-MBR-B99")
    assert "SS-MBR-B99" not in r
    assert "SS-MBR-B24" in r and "SS-MBR-001" in r


def test_identities_are_listed_in_class_then_sequence_order():
    r = _register()
    order = [i.canonical_id for i in r.identities()]
    assert order == sorted(order, key=lambda n: (
        CLASS_CODES.index(n.split("-", 1)[1].rsplit("-", 1)[0]), n))


# ----------------------------------------------------------------------- persistence
def test_round_trip_keeps_numbers_and_never_reuses_a_dropped_number():
    r = _register()
    data = r.to_mapping()
    assert data["scheme_version"] == SCHEME_VERSION
    assert data["scheme_status"] == SCHEME_STATUS == "APPROVED_BY_CHAD_SUNDE_2026-11-23_CONFIRMED_IN_CHAT_2026-11-30_AUTHORITY_NOT_VERIFIED"
    assert all(d["scheme_status"] == "APPROVED_BY_CHAD_SUNDE_2026-11-23_CONFIRMED_IN_CHAT_2026-11-30_AUTHORITY_NOT_VERIFIED" for d in data["drawings"])
    back = IdentityRegister.from_mapping(data)
    assert back.to_mapping() == data
    # drop the highest MBR drawing from the file, but keep the declared next sequence
    kept = dict(data)
    kept["drawings"] = [d for d in data["drawings"] if d["canonical_id"] != "SS-MBR-002"]
    again = IdentityRegister.from_mapping(kept)
    assert again.assign("MBR", "run:new").canonical_id == "SS-MBR-003"


def test_next_sequence_is_at_least_one_past_the_highest_used():
    r = _register()
    data = r.to_mapping()
    data["next_sequence"] = {"MBR": 1}          # a stale or hostile counter
    back = IdentityRegister.from_mapping(data)
    assert back.assign("MBR", "run:z").canonical_id == "SS-MBR-003"


@pytest.mark.parametrize("mutate", [
    lambda d: d.update(scheme_version="other"),
    lambda d: d["drawings"][0].update(class_code="XYZ"),
    lambda d: d["drawings"][1].update(canonical_id="SS-PLT-001"),
    lambda d: d["drawings"][1].update(canonical_id="SS-PLT-002"),   # right sequence, wrong class
    lambda d: d["drawings"][1].update(canonical_id="not-a-number"),
    lambda d: d["drawings"][1].update(sequence=9),
    lambda d: d["drawings"][1].update(sequence=True),
    lambda d: d["drawings"][1].update(subject_key=""),
    lambda d: d["drawings"].append(dict(d["drawings"][1])),
    lambda d: d["drawings"][2].update(legacy_aliases=["SS-MBR-B24"]),
    lambda d: d.update(next_sequence={"MBR": "3"}),
])
def test_a_damaged_register_file_is_refused(mutate):
    data = _register().to_mapping()
    mutate(data)
    with pytest.raises(IdentityError):
        IdentityRegister.from_mapping(data)


# ----------------------------------------------------------------------- cross-references
def test_references_resolve_through_aliases_to_canonical_numbers():
    r = _register()
    report = check_cross_references(r, [
        CrossReference("SS-MBR-B24", "SS-DWG-X-0F0F0F0F", "CONNECTION"),
        CrossReference("SS-CON-001", "SS-PLT-001", "PART"),
        CrossReference("SS-ASM-001", "SS-MBR-002", "MEMBER"),
    ])
    assert report.ok
    assert report.resolved == (
        ("SS-MBR-001", "SS-CON-001", "CONNECTION"),
        ("SS-CON-001", "SS-PLT-001", "PART"),
        ("SS-ASM-001", "SS-MBR-002", "MEMBER"),
    )


@pytest.mark.parametrize("ref,reason", [
    (CrossReference("SS-MBR-B99", "SS-CON-001", "CONNECTION"), "SOURCE_UNKNOWN"),
    (CrossReference("SS-MBR-001", "SS-CON-099", "CONNECTION"), "TARGET_UNKNOWN"),
    (CrossReference("SS-MBR-001", "SS-MBR-B24", "MEMBER"), "SELF_REFERENCE"),
    (CrossReference("SS-MBR-001", "SS-CON-001", "WELD"), "UNKNOWN_RELATION"),
    (CrossReference("SS-MBR-001", "SS-CON-001", ""), "UNKNOWN_RELATION"),
])
def test_a_broken_reference_is_reported_never_dropped(ref, reason):
    report = check_cross_references(_register(), [ref])
    assert not report.ok
    assert report.resolved == ()
    assert [b["reason"] for b in report.broken] == [reason]


def test_a_reference_to_a_drawing_outside_the_package_is_broken():
    r = _register()
    refs = [CrossReference("SS-MBR-001", "SS-CON-001", "CONNECTION"),
            CrossReference("SS-CON-001", "SS-MBR-002", "MEMBER")]
    report = check_cross_references(r, refs, members=["SS-MBR-B24", "SS-DWG-X-0F0F0F0F"])
    assert [b["reason"] for b in report.broken] == ["TARGET_NOT_IN_PACKAGE"]
    assert len(report.resolved) == 1
    report = check_cross_references(r, refs, members=["SS-DWG-X-0F0F0F0F"])
    assert [b["reason"] for b in report.broken] == [
        "SOURCE_NOT_IN_PACKAGE", "TARGET_NOT_IN_PACKAGE"]


def test_bad_and_good_references_are_all_accounted_for():
    refs = [CrossReference("SS-MBR-001", "SS-CON-001", "CONNECTION"),
            CrossReference("SS-MBR-001", "nope", "CONNECTION")]
    report = check_cross_references(_register(), refs)
    assert len(report.resolved) + len(report.broken) == len(refs)


@pytest.mark.parametrize("number,expected", [
    ("SS-GA-001", "GA"), ("SS-ASM-D38", "ASM"), ("SS-MBR-B24", "MBR"),
    ("SS-DWG-P-1A2B3C4D", "PLT"), ("SS-DWG-X-0F0F0F0F", "CON"), ("SS-SCH-C-001", "SCH-C"),
    ("SS-SCH-M-002", "SCH-M"), ("SS-BLT-001", "BLT"), ("SS-COV-001", "COV"),
    ("SS-REG-001", "REG"), ("SS-SUM-001", "SUM"), ("SS-STD-001", "STD"),
    ("SS-DWG-C-1A2B3C4D", None), ("SS-ARR-001", None), ("RANDOM", None), ("", None),
])
def test_legacy_prefixes_map_to_classes_and_unknown_ones_to_nothing(number, expected):
    from app.cad_engine.drawing_identity import class_for_legacy_number
    assert class_for_legacy_number(number) == expected
