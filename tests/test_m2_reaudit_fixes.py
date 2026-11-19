"""M2 re-audit (20 Nov 2026) fixes: F1 content-bound authority seal, F2 overlay fail-closed.

F1: the authority proof on a ConfirmationRecord / ProjectRoleVerification must vouch for
the exact content it was issued for.  Copying a valid record with any field changed
(dataclasses.replace) must leave it untrusted.
F2: field_conflict_overlay._part_field_status must not turn a supplied but unrecognised
field_evidence_status into FACT.
"""
from __future__ import annotations

import copy
import dataclasses
import pickle
from types import SimpleNamespace

import pytest

from app.cad_engine.evidence_vocabulary import ConfirmationRecord
from app.cad_engine.field_conflict_overlay import _part_field_status
from app.cad_engine.field_evidence_status import FACT, NOT_ESTABLISHED
from app.cad_engine.human_decision import ProjectRoleVerification
from tests.confirmation_test_support import (
    synthetic_confirmation,
    trusted_project_role_verification,
)

# ---------------------------------------------------------------- F1: confirmation record
CONFIRMATION_CHANGES = {
    "field": "weld_size",
    "value": "999",
    "confirmed_by": "Someone Else",
    "role": "FABRICATOR",
    "confirmed_on": "2030-01-01",
    "source_reference": "made up",
    "project_id": "OTHER",
    "entity_id": "OTHER",
    "authority_reference": "OTHER-REF",
    "authority_basis": "OTHER_BASIS",
    "identity_status": "NOT_RECORDED",
    "note": "edited",
}


def test_valid_record_is_valid_before_any_change():
    record = synthetic_confirmation()
    assert record.valid and record.authority_trusted


@pytest.mark.parametrize("name,new_value", sorted(CONFIRMATION_CHANGES.items()))
def test_changing_any_single_field_of_a_valid_record_makes_it_untrusted(name, new_value):
    record = synthetic_confirmation()
    try:
        changed = dataclasses.replace(record, **{name: new_value})
    except Exception:  # a refusal at construction is also fail-closed
        return
    assert not changed.authority_trusted
    assert not changed.valid


def test_replace_keeping_every_field_identical_stays_trusted():
    record = synthetic_confirmation()
    same = dataclasses.replace(record)
    assert same.authority_trusted and same.valid


def test_value_type_change_is_detected():
    record = synthetic_confirmation(value=1)
    changed = dataclasses.replace(record, value=1.0)
    assert not changed.authority_trusted
    changed = dataclasses.replace(record, value=True)
    assert not changed.authority_trusted


def test_the_full_laundering_case_from_the_audit_is_untrusted():
    record = synthetic_confirmation()
    laundered = dataclasses.replace(
        record, project_id="OTHER", entity_id="OTHER", field="weld_size",
        value="999", confirmed_by="Anyone", confirmed_on="2030-01-01",
        source_reference="made up")
    assert not laundered.valid
    assert "AUTHORITY_NOT_TRUSTED" in laundered.invalid_reasons


def test_copies_and_pickles_behave_as_intended():
    record = synthetic_confirmation()
    assert copy.copy(record).authority_trusted          # identical content
    assert not copy.deepcopy(record).authority_trusted  # seal is not carried across
    assert not pickle.loads(pickle.dumps(record)).authority_trusted


def test_a_verification_seal_cannot_be_moved_onto_a_confirmation():
    verification = trusted_project_role_verification()
    record = synthetic_confirmation()
    stolen = dataclasses.replace(record, _authority_token=verification.authority_token)
    assert not stolen.authority_trusted


def test_a_seal_from_another_record_cannot_be_reused():
    donor = synthetic_confirmation(entity_id="P1")
    target = synthetic_confirmation(entity_id="P2", _authority_token=None)
    assert not target.authority_trusted
    graft = dataclasses.replace(target, _authority_token=donor._authority_token)
    assert not graft.authority_trusted


def test_hand_built_record_is_still_invalid():
    record = ConfirmationRecord(
        field="bolt_grade", value="8.8/S", confirmed_by="X", role="ENGINEER",
        confirmed_on="2026-11-20", source_reference="S1", project_id="P", entity_id="E",
        authority_reference="R", authority_verified=True, authority_basis="B",
        identity_status="AUTHENTICATED_WORKSPACE_MEMBER")
    assert not record.authority_trusted and not record.valid


# ------------------------------------------------------------ F1: project role verification
VERIFICATION_CHANGES = {
    "project_id": "OTHER",
    "user_id": "evil-user",
    "role": "FABRICATOR",
    "authority_reference": "OTHER-REF",
    "verification_basis": "OTHER_BASIS",
    "blocking_reasons": ("x",),
}


def test_valid_verification_is_trusted_before_any_change():
    verification = trusted_project_role_verification()
    assert verification.verified and verification.authority_trusted


@pytest.mark.parametrize("name,new_value", sorted(VERIFICATION_CHANGES.items()))
def test_changing_any_single_field_of_a_verification_makes_it_untrusted(name, new_value):
    verification = trusted_project_role_verification()
    try:
        changed = dataclasses.replace(verification, **{name: new_value})
    except Exception:
        return
    assert not changed.authority_trusted


def test_laundered_verification_does_not_pass_confirmation_gate_checks():
    verification = trusted_project_role_verification()
    laundered = dataclasses.replace(
        verification, project_id="OTHER", user_id="evil-user", role="FABRICATOR")
    assert not laundered.authority_trusted


def test_hand_built_verification_is_untrusted():
    verification = ProjectRoleVerification(
        verified=True, project_id="P", user_id="u", role="ENGINEER",
        authority_reference="R", verification_basis="B")
    assert not verification.authority_trusted


# ------------------------------------------------------------------- F2: overlay fail-closed
def _part(status):
    return SimpleNamespace(
        outline_thickness_mm=12.0,
        field_status={},
        field_evidence_status={} if status is None else {"outline_thickness_mm": status},
    )


@pytest.mark.parametrize("status", [
    "OBSERVED", "CONFIRMED", "ASSUMED", "CANDIDATE", "REQUIRES_APPROVAL",
    "PROMOTED_DERIVED", "ARBITRARY_UNKNOWN_STATUS", "bogus", "", "  ", 7,
])
def test_unrecognised_evidence_status_never_becomes_fact(status):
    result, reason = _part_field_status(_part(status), "outline_thickness_mm")
    assert result == NOT_ESTABLISHED
    assert reason and reason.startswith("UNRECOGNISED_EVIDENCE_STATUS")


def test_recognised_printed_fact_is_still_fact():
    result, reason = _part_field_status(_part("A_PRINTED_FACT"), "outline_thickness_mm")
    assert result == FACT and reason == "A_PRINTED_FACT"


def test_no_supplied_status_keeps_legacy_value_behaviour():
    result, reason = _part_field_status(_part(None), "outline_thickness_mm")
    assert result == FACT and reason is None
    empty = SimpleNamespace(outline_thickness_mm=None, field_status={}, field_evidence_status={})
    assert _part_field_status(empty, "outline_thickness_mm")[0] == NOT_ESTABLISHED


def test_seals_are_bound_to_their_kind():
    from app.cad_engine.evidence_vocabulary import _issue_seal, _seal_is_valid
    parts = ("a", "b")
    seal = _issue_seal("kind-one", parts)
    assert _seal_is_valid(seal, "kind-one", parts)
    assert not _seal_is_valid(seal, "kind-two", parts)
    assert not _seal_is_valid(seal, "kind-one", ("a", "c"))
    assert not _seal_is_valid(None, "kind-one", parts)
    assert not _seal_is_valid(object(), "kind-one", parts)
