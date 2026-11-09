"""M4 — reusable weld interpretation, association and general-note verification.

WHAT THIS PROVES
================
1. The corpus's DISTINCT callouts are interpreted only as far as their wording states, and no
   further: `FWAR` is all-round but not continuous; `CONT. F.W` is continuous but NOT all-round.
2. An unstated weld size is AMBIGUOUS, not defaulted.
3. A general note is never a located weld; the two never convert into each other.
4. A located callout is associated only on explicit, same-record evidence. The quarantined
   Sarsfield Detail 30/S102 record is REFUSED for content even though its detail, page and weld
   size all match — a matching size is never evidence of association.
5. The verifier parses the printed general-weld note and compares it with the reviewed
   requirement; missing, duplicated or altered notes fail.

CORPUS DENOMINATOR (stated, not inferred)
=========================================
Five distinct source weld callouts, counted once per distinct wording/record:

  general:  `ALL WELDS 6 mm FWAR UNO`                      (Selby, 7 sheet occurrences -> 1)
            `ALL WELDS 6 mm CONT. F.W. (SP E48XX)UNO`      (Sarsfield FABS 002 p2)
  located:  `6mm FWAR TO PFC`                              (S401 p12, 30/S102)
            `6 FWAR`                                       (S401 p12, 38/S101)
            `100x10 EA FWAR`                               (S401 p12, 20/S101, ambiguous)

Two general + three located; four supported + one ambiguous. The 110 captured `welds[]` entries
collapse to two tokens (`fillet 6`, `fillet 8`) and are AI observations, NOT callouts.

PROOF KIND: pure contracts and captured fixtures; no database, Storage or network.
"""
from __future__ import annotations

import ast
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.cad_engine import drawing_contracts
from app.cad_engine.weld_association import (
    REASON_CONTENT_QUARANTINED,
    REASON_DETAIL_MISMATCH,
    REASON_NO_MEMBERS,
    REASON_NO_TARGET_MEMBER,
    REASON_NOT_LOCATED,
    REASON_TARGET_UNSTATED as ASSOCIATION_TARGET_UNSTATED,
    STATUS_ASSOCIATED,
    STATUS_REFUSED,
    STATUS_UNRESOLVED,
    associate_located_weld,
)
from app.cad_engine.weld_interpretation import (
    REASON_NO_WELD_SIZE,
    REASON_NO_WELD_WORDING,
    REASON_SIZE_OUT_OF_RANGE,
    REASON_TARGET_UNSTATED,
    SCOPE_GENERAL,
    SCOPE_LOCATED,
    STATUS_AMBIGUOUS,
    STATUS_INTERPRETED,
    STATUS_UNINTERPRETED,
    interpret_general_note,
    interpret_located_callout,
)
from app.cad_engine.drawing_output_verification import _weld_note_structure_failure

REPO_ROOT = Path(__file__).resolve().parents[1]

#: The five distinct source weld callouts, with the number of sheet occurrences each collapses.
CORPUS_CALLOUTS = (
    ("ALL WELDS 6 mm FWAR UNO", SCOPE_GENERAL, 7),
    ("ALL WELDS 6 mm CONT. F.W. (SP E48XX)UNO", SCOPE_GENERAL, 1),
    ("6mm FWAR TO PFC", SCOPE_LOCATED, 1),
    ("6 FWAR", SCOPE_LOCATED, 1),
    ("100x10 EA FWAR", SCOPE_LOCATED, 1),
)


# --------------------------------------------------------------------------------------
# 1. Corpus denominator is stated and collapses repeats.
# --------------------------------------------------------------------------------------
def test_the_distinct_callout_denominator_is_five_and_repeats_are_not_counted():
    assert len(CORPUS_CALLOUTS) == 5
    general = [row for row in CORPUS_CALLOUTS if row[1] == SCOPE_GENERAL]
    located = [row for row in CORPUS_CALLOUTS if row[1] == SCOPE_LOCATED]
    assert len(general) == 2 and len(located) == 3
    # The Selby note appears on seven sheets but is ONE callout.
    assert sum(count for _, _, count in CORPUS_CALLOUTS) == 11
    assert len({text for text, _, _ in CORPUS_CALLOUTS}) == 5


# --------------------------------------------------------------------------------------
# 2. General interpretation — only what the wording states.
# --------------------------------------------------------------------------------------
def test_the_selby_note_interprets_as_fillet_all_round_default():
    result = interpret_general_note("ALL WELDS 6 mm FWAR UNO")
    assert result.status == STATUS_INTERPRETED
    assert result.scope == SCOPE_GENERAL
    assert (result.weld_type, result.size_mm) == ("fillet", 6.0)
    assert result.all_round is True
    assert result.default_scope is True
    # FWAR does not state continuity.
    assert result.continuity is None


def test_the_sarsfield_note_is_continuous_and_not_all_round():
    for text in ("ALL WELDS 6 mm CONT. F.W. (SP E48XX)UNO",
                 "ALL WELDS 6 mm CONT. F.W. UNO",
                 "ALL WELDS 6 mm CONT F.W UNO"):
        result = interpret_general_note(text)
        assert result.status == STATUS_INTERPRETED, text
        assert (result.weld_type, result.size_mm) == ("fillet", 6.0)
        assert result.all_round is False, text       # CONT is not FWAR
        assert result.continuity == "CONTINUOUS"
        assert result.default_scope is True


@pytest.mark.parametrize("text", [
    "WELD ALL ROUND",
    "6mm FWAR TO PFC",                 # a located callout, not a general note
    "ALL WELDS 6 mm",
    "ALL WELDS 6 mm FWAR",
])
def test_an_unsupported_general_wording_is_uninterpreted_and_preserved(text):
    result = interpret_general_note(text)
    assert result.status == STATUS_UNINTERPRETED
    assert result.callout == " ".join(text.split())
    assert result.weld_type is None and result.size_mm is None
    assert REASON_NO_WELD_WORDING in result.reasons


def test_an_implausible_size_is_refused_not_clamped():
    result = interpret_general_note("ALL WELDS 50 mm FWAR UNO")
    assert result.status == STATUS_UNINTERPRETED
    assert REASON_SIZE_OUT_OF_RANGE in result.reasons


# --------------------------------------------------------------------------------------
# 3. Located interpretation — a target family is not a member identity.
# --------------------------------------------------------------------------------------
def test_the_detail_30_callout_interprets_with_a_target_family_only():
    result = interpret_located_callout("6mm FWAR TO PFC")
    assert result.status == STATUS_INTERPRETED
    assert result.scope == SCOPE_LOCATED
    assert (result.weld_type, result.size_mm) == ("fillet", 6.0)
    assert result.all_round is True
    assert result.target_family == "PFC"
    assert result.default_scope is False


def test_a_located_callout_without_a_target_is_interpreted_but_unresolved():
    result = interpret_located_callout("6 FWAR")
    assert result.status == STATUS_INTERPRETED
    assert result.target_family is None
    assert REASON_TARGET_UNSTATED in result.reasons


def test_a_callout_with_no_weld_size_is_ambiguous_not_defaulted():
    result = interpret_located_callout("100x10 EA FWAR")
    assert result.status == STATUS_AMBIGUOUS
    assert result.size_mm is None
    assert REASON_NO_WELD_SIZE in result.reasons


# --------------------------------------------------------------------------------------
# 4. Association — explicit same-record evidence only.
# --------------------------------------------------------------------------------------
def _members(**families):
    return dict(families)


def test_the_quarantined_detail_30_record_is_refused_despite_address_and_size_match():
    callout = interpret_located_callout("6mm FWAR TO PFC")
    association = associate_located_weld(
        callout, callout_detail="30/S102", connection_detail="30/S102",
        member_families=_members(P1="PFC"), content_verified=False)
    assert association.status == STATUS_REFUSED
    assert association.reasons == (REASON_CONTENT_QUARANTINED,)


def test_content_verification_and_detail_together_allow_the_rule_to_associate():
    # RULE demonstration on the 30/S102 callout with its content assumed verified. This is not
    # a corpus claim: the corpus record is quarantined (previous test).
    callout = interpret_located_callout("6mm FWAR TO PFC")
    association = associate_located_weld(
        callout, callout_detail="30/S102", connection_detail="30/S102",
        member_families=_members(P1="PFC", S1="SHS"), content_verified=True)
    assert association.status == STATUS_ASSOCIATED
    assert association.member_marks == ("P1",)


def test_a_detail_mismatch_is_refused():
    callout = interpret_located_callout("6mm FWAR TO PFC")
    association = associate_located_weld(
        callout, callout_detail="30/S102", connection_detail="36/S102",
        member_families=_members(P1="PFC"), content_verified=True)
    assert association.status == STATUS_REFUSED
    assert association.reasons == (REASON_DETAIL_MISMATCH,)


def test_no_recorded_members_is_unresolved():
    callout = interpret_located_callout("6mm FWAR TO PFC")
    association = associate_located_weld(
        callout, callout_detail="30/S102", connection_detail="30/S102",
        member_families={}, content_verified=True)
    assert association.status == STATUS_UNRESOLVED
    assert association.reasons == (REASON_NO_MEMBERS,)


def test_a_named_family_with_no_matching_member_is_unresolved():
    callout = interpret_located_callout("6mm FWAR TO PFC")
    association = associate_located_weld(
        callout, callout_detail="30/S102", connection_detail="30/S102",
        member_families=_members(S1="SHS", U1="UB"), content_verified=True)
    assert association.status == STATUS_UNRESOLVED
    assert association.reasons == (REASON_NO_TARGET_MEMBER,)


def test_a_callout_without_a_stated_target_cannot_be_associated():
    # `6 FWAR` names no member and no family; proximity or a shared page is not evidence.
    callout = interpret_located_callout("6 FWAR")
    association = associate_located_weld(
        callout, callout_detail="38/S101", connection_detail="38/S101",
        member_families=_members(B15="UC", B16="PFC"), content_verified=True)
    assert association.status == STATUS_UNRESOLVED
    assert association.reasons == (ASSOCIATION_TARGET_UNSTATED,)


def test_a_general_note_can_never_be_associated_with_a_joint():
    note = interpret_general_note("ALL WELDS 6 mm FWAR UNO")
    association = associate_located_weld(
        note, callout_detail=None, connection_detail=None,
        member_families=_members(P1="PFC"), content_verified=True)
    assert association.status == STATUS_REFUSED
    assert association.reasons == (REASON_NOT_LOCATED,)


# --------------------------------------------------------------------------------------
# 5. General note output and independent verification.
# --------------------------------------------------------------------------------------
def _requirement(**overrides):
    values = dict(weld_type="fillet", size_mm=6.0, all_round=True, default_scope=True)
    values.update(overrides)
    return SimpleNamespace(**values)


def test_the_general_note_keeps_its_non_located_wording():
    line = drawing_contracts.format_general_weld_note(
        weld_type="fillet", size_mm=6.0, all_round=True, default_scope=True)
    assert line == ("WELD REQUIRED: FILLET 6 mm, ALL ROUND, UNLESS NOTED OTHERWISE "
                    "— GENERAL SOURCE REQUIREMENT, NOT A LOCATED WELD")


def test_the_note_parser_reads_the_flags_separately():
    line = drawing_contracts.format_general_weld_note(
        weld_type="fillet", size_mm=6.0, all_round=False, default_scope=True)
    parsed = drawing_contracts.parse_general_weld_note(line)
    assert parsed.occurrences == 1
    assert parsed.weld_type == "FILLET" and parsed.size_mm == 6.0
    assert parsed.all_round is False and parsed.default_scope is True


def test_the_verifier_detects_a_missing_duplicated_or_altered_note():
    good = drawing_contracts.format_general_weld_note(
        weld_type="fillet", size_mm=6.0, all_round=True, default_scope=True)
    requirement = _requirement()
    assert _weld_note_structure_failure(requirement, good) is None
    # No requirement supplied: unchanged behaviour, nothing checked.
    assert _weld_note_structure_failure(None, "") is None
    # Missing.
    assert "not printed" in _weld_note_structure_failure(requirement, "PLATE: 1 × 1 × 1 mm")
    # Duplicated.
    assert "printed 2 times" in _weld_note_structure_failure(requirement, good + " " + good)
    # Altered size.
    altered = drawing_contracts.format_general_weld_note(
        weld_type="fillet", size_mm=8.0, all_round=True, default_scope=True)
    assert "printed weld size" in _weld_note_structure_failure(requirement, altered)
    # Altered treatment.
    no_round = drawing_contracts.format_general_weld_note(
        weld_type="fillet", size_mm=6.0, all_round=False, default_scope=True)
    assert "ALL ROUND" in _weld_note_structure_failure(requirement, no_round)


def test_the_generator_and_verifier_share_the_note_grammar():
    import app.drawing_generator.interface as interface
    import app.cad_engine.drawing_output_verification as verification
    assert interface.drawing_contracts is drawing_contracts
    assert verification.drawing_contracts is drawing_contracts


def test_the_new_modules_are_dependency_light():
    for name in ("weld_interpretation.py", "weld_association.py"):
        path = REPO_ROOT / "app" / "cad_engine" / name
        tree = ast.parse(path.read_text(encoding="utf-8"))
        roots = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                roots.update(alias.name.split(".")[0] for alias in node.names)
            elif isinstance(node, ast.ImportFrom):
                roots.add((node.module or "").split(".")[0])
        assert roots <= {"__future__", "dataclasses", "re", "collections", "typing",
                         "app"}, path.name
        text = path.read_text(encoding="utf-8").lower()
        assert "cadquery" not in text and "supabase" not in text and "pypdf" not in text
