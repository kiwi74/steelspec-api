"""A006 IDENTITY REVIEW WORKFLOW — PERSISTENCE, HISTORY AND FROZEN-GENERATION INVARIANCE.

WHAT THIS PROVES
================
A reviewer can inspect every proposal's evidence, contradictions, missing evidence, directness
and audit history, and record confirm/reject/correct/defer decisions in an append-only JSONL
log. Reload replays the log onto the same frozen generation and reproduces the decisions. A
refused transition writes nothing. Corrupt, gapped, tampered or foreign-generation logs are
refused. No decision changes the frozen generation, its mapping or its fingerprint, and no
CONFIRMED identity becomes independent verification or fabrication readiness.

The generation here is a synthetic structural-only generation; the identity seed uses the real
A006 evidence records. No production database/credentials are involved.
"""
from __future__ import annotations

import dataclasses
import json
import os
from pathlib import Path

os.environ.setdefault("SUPABASE_URL", "https://a006-review-store.test.supabase.co")
os.environ.setdefault(
    "SUPABASE_SERVICE_ROLE_KEY", "a006-review-store-placeholder-not-a-credential")

import pytest  # noqa: E402

from app.cad_engine.a006_design_generation import (  # noqa: E402
    design_source_schedule_for_project,
    generation_fingerprint,
    DesignSourceGeneration,
)
from app.cad_engine.a006_identity_matching import (  # noqa: E402
    A006IdentityReview,
    REFUSED_CONTRADICTION,
    STATUS_AMBIGUOUS,
    STATUS_CONFIRMED,
    STATUS_PROVISIONAL,
    STATUS_REJECTED,
    IdentityMatchRefused,
    seed_a006_identity_hypotheses,
)
from app.cad_engine.a006_identity_review_store import (  # noqa: E402
    ACTION_CONFIRM,
    ACTION_CORRECT,
    ACTION_DEFER,
    ACTION_REJECT,
    A006IdentityDecisionStore,
    A006ReviewStoreError,
    DECISION_SCHEMA,
    STORE_ACTION_INVALID,
    STORE_CORRECTED_MARK_REQUIRED,
    STORE_CORRUPT_TRAILING_RECORD,
    STORE_FIELD_REQUIRED,
    STORE_GENERATION_MISMATCH,
    STORE_LINE_INVALID,
    STORE_REPLAY_MISMATCH,
    STORE_SEED_MISMATCH,
    STORE_SEED_UNBOUND,
    STORE_SEQUENCE_INVALID,
    STORE_STALE_OR_TAMPERED,
    STORE_UNKNOWN_MATCH,
)
from tests.test_real_world_a006_identity_matching import (  # noqa: E402
    synthetic_provisional,
)
from tests.test_real_world_a006_source_role_gate import (  # noqa: E402
    PROJECT,
    STRUCTURAL,
    build_store,
    synthetic_page,
)

B8 = "a006-id-b8-055x"
CL006 = "a006-id-b16-cl006"
B6 = "a006-id-b6-054x"
PL032 = "a006-id-pl032-unresolved"

#: The seed fingerprint recorded in the pre-correction
#: `a006-identity-review-workflow.json`. A log carrying this fingerprint belongs to a
#: seed whose B6/B16/C1 evidence has since been source-verified; it must be refused
#: rather than replayed onto the corrected proposals.
PRE_CORRECTION_SEED_FINGERPRINT = (
    "82afdbf1315b6fa18dec27b3151b7fe10434f109fbea2f1321ff56f2b9658fe8")


@pytest.fixture(scope="module")
def generation():
    store = build_store([
        {"source": STRUCTURAL, "document_id": "doc-structural",
         "drawing_id": "drawing-structural",
         "pages": [synthetic_page(1, [], drawing_number="SYNTHETIC-STRUCT.01")]},
    ])
    return design_source_schedule_for_project(PROJECT, "A006", repository=store)


@pytest.fixture
def seed(generation):
    return seed_a006_identity_hypotheses(generation=generation)


@pytest.fixture
def provisional_seed(seed, generation):
    """The seed plus a clearly synthetic provisional match for review-operation tests."""
    return dataclasses.replace(
        seed, matches=seed.matches + (synthetic_provisional(generation),))


@pytest.fixture
def store(tmp_path, seed):
    return A006IdentityDecisionStore(tmp_path / "decisions.jsonl", seed)


@pytest.fixture
def provisional_store(tmp_path, provisional_seed):
    return A006IdentityDecisionStore(
        tmp_path / "decisions.jsonl", provisional_seed)


def _decide(store, match_id, action, **kwargs):
    values = dict(reviewer="engineer-a", recorded_on="2026-10-30",
                  note="Review decision recorded for the test.")
    values.update(kwargs)
    return store.record_decision(match_id, action, **values)


def _line_count(path: Path) -> int:
    if not path.exists():
        return 0
    return len(path.read_text().splitlines())


# ======================================================================================
# 1. Append, reload and history.
# ======================================================================================
def test_confirm_is_persisted_and_reloaded(tmp_path, provisional_seed, generation):
    path = tmp_path / "decisions.jsonl"
    store = A006IdentityDecisionStore(path, provisional_seed)
    match_id = "synthetic-provisional"
    review, event = _decide(store, match_id, ACTION_CONFIRM, note="synthetic confirm")

    assert review.match(match_id).status == STATUS_CONFIRMED
    assert event["sequence"] == 1
    assert _line_count(path) == 1

    reloaded = A006IdentityDecisionStore(path, provisional_seed).load()
    match = reloaded.match(match_id)
    assert match.status == STATUS_CONFIRMED
    assert match.engineering_confirmed is True
    assert match.independently_verified is False
    assert match.original_marks == ("B8", "055X")
    assert [entry.action for entry in match.audit] == ["PROPOSED", "CONFIRMED"]
    assert generation_fingerprint(generation) == provisional_seed.generation_fingerprint


def test_reject_correct_defer_are_persisted_in_sequence(tmp_path, seed):
    path = tmp_path / "decisions.jsonl"
    store = A006IdentityDecisionStore(path, seed)
    _decide(store, CL006, ACTION_REJECT, reviewer="engineer-b", note="Not accepted.")
    _decide(store, B8, ACTION_CORRECT, corrected_mark="055X-ALT",
            reviewer="engineer-b", note="Different shop mark proposed.")
    _decide(store, B6, ACTION_DEFER, reviewer="engineer-c", note="Contradiction open.")

    events = A006IdentityDecisionStore(path, seed).events()
    assert [event["sequence"] for event in events] == [1, 2, 3]
    assert [event["action"] for event in events] == [
        ACTION_REJECT, ACTION_CORRECT, ACTION_DEFER]

    reloaded = A006IdentityDecisionStore(path, seed).load()
    assert reloaded.match(CL006).status == STATUS_REJECTED
    corrected = reloaded.match(B8)
    assert corrected.status == STATUS_PROVISIONAL
    assert corrected.proposed_corresponding_mark == "055X-ALT"
    assert corrected.original_marks == ("B8", "055X")
    assert reloaded.match(B6).status == STATUS_AMBIGUOUS
    assert reloaded.match(B6).reviewer_decision == "DEFERRED"


def test_two_store_instances_append_without_overwriting(tmp_path, provisional_seed):
    path = tmp_path / "decisions.jsonl"
    first = A006IdentityDecisionStore(path, provisional_seed)
    second = A006IdentityDecisionStore(path, provisional_seed)
    _decide(first, "synthetic-provisional", ACTION_CONFIRM, reviewer="reviewer-1")
    _decide(second, CL006, ACTION_REJECT, reviewer="reviewer-2")

    events = A006IdentityDecisionStore(path, provisional_seed).events()
    assert [event["sequence"] for event in events] == [1, 2]
    assert [event["reviewer"] for event in events] == ["reviewer-1", "reviewer-2"]
    reloaded = A006IdentityDecisionStore(path, provisional_seed).load()
    assert reloaded.match("synthetic-provisional").status == STATUS_CONFIRMED
    assert reloaded.match(CL006).status == STATUS_REJECTED


def test_history_is_scoped_and_replay_validated(tmp_path, provisional_seed):
    path = tmp_path / "decisions.jsonl"
    store = A006IdentityDecisionStore(path, provisional_seed)
    _decide(store, "synthetic-provisional", ACTION_CONFIRM)
    _decide(store, CL006, ACTION_REJECT)
    assert [event["action"] for event in store.history("synthetic-provisional")] == [
        ACTION_CONFIRM]
    assert [event["action"] for event in store.history(CL006)] == [ACTION_REJECT]
    assert store.history(B6) == ()


# ======================================================================================
# 2. Refusals write nothing; invalid transitions stay refused.
# ======================================================================================
def test_refused_confirm_writes_nothing(tmp_path, seed):
    path = tmp_path / "decisions.jsonl"
    store = A006IdentityDecisionStore(path, seed)
    with pytest.raises(IdentityMatchRefused) as raised:
        _decide(store, B6, ACTION_CONFIRM)
    assert raised.value.code == REFUSED_CONTRADICTION
    assert _line_count(path) == 0
    assert store.load().match(B6).status == STATUS_AMBIGUOUS

    with pytest.raises(IdentityMatchRefused):
        _decide(store, PL032, ACTION_CONFIRM)
    assert _line_count(path) == 0


def test_missing_fields_and_invalid_actions_write_nothing(tmp_path, seed):
    path = tmp_path / "decisions.jsonl"
    store = A006IdentityDecisionStore(path, seed)
    for kwargs in (
        dict(reviewer="", recorded_on="2026-10-30", note="x"),
        dict(reviewer="reviewer", recorded_on="", note="x"),
        dict(reviewer="reviewer", recorded_on="2026-10-30", note=""),
    ):
        with pytest.raises(A006ReviewStoreError) as raised:
            store.record_decision(B8, ACTION_CONFIRM, **kwargs)
        assert raised.value.code == STORE_FIELD_REQUIRED
    with pytest.raises(A006ReviewStoreError) as raised:
        store.record_decision(B8, "APPROVE", reviewer="r", recorded_on="2026-10-30",
                              note="x")
    assert raised.value.code == STORE_ACTION_INVALID
    with pytest.raises(A006ReviewStoreError) as raised:
        store.record_decision(B8, ACTION_CORRECT, reviewer="r",
                              recorded_on="2026-10-30", note="x")
    assert raised.value.code == STORE_CORRECTED_MARK_REQUIRED
    with pytest.raises(A006ReviewStoreError) as raised:
        store.record_decision("unknown", ACTION_REJECT, reviewer="r",
                              recorded_on="2026-10-30", note="x")
    assert raised.value.code == STORE_UNKNOWN_MATCH
    assert _line_count(path) == 0


def test_a_rejected_match_cannot_be_confirmed(tmp_path, seed):
    path = tmp_path / "decisions.jsonl"
    store = A006IdentityDecisionStore(path, seed)
    _decide(store, CL006, ACTION_REJECT)
    with pytest.raises(IdentityMatchRefused):
        _decide(store, CL006, ACTION_CONFIRM)
    assert _line_count(path) == 1
    assert store.load().match(CL006).status == STATUS_REJECTED


# ======================================================================================
# 3. Corrupt, gapped, tampered or foreign logs are refused.
# ======================================================================================
def _write_valid_event(path: Path, store, *, match_id=B8, action=ACTION_REJECT):
    _decide(store, match_id, action)
    return json.loads(path.read_text().splitlines()[0])


def test_corrupt_trailing_record_is_refused(tmp_path, seed):
    path = tmp_path / "decisions.jsonl"
    store = A006IdentityDecisionStore(path, seed)
    _decide(store, B8, ACTION_REJECT)
    path.write_text(path.read_text().rstrip("\n"))
    with pytest.raises(A006ReviewStoreError) as raised:
        store.load()
    assert raised.value.code == STORE_CORRUPT_TRAILING_RECORD


def test_invalid_json_line_is_refused(tmp_path, seed):
    path = tmp_path / "decisions.jsonl"
    store = A006IdentityDecisionStore(path, seed)
    _decide(store, B8, ACTION_REJECT)
    path.write_text("{not json}\n")
    with pytest.raises(A006ReviewStoreError) as raised:
        store.load()
    assert raised.value.code == STORE_LINE_INVALID


def test_sequence_gap_is_refused(tmp_path, seed):
    path = tmp_path / "decisions.jsonl"
    store = A006IdentityDecisionStore(path, seed)
    event = _write_valid_event(path, store)
    event["sequence"] = 2
    path.write_text(json.dumps(event, sort_keys=True) + "\n")
    with pytest.raises(A006ReviewStoreError) as raised:
        store.load()
    assert raised.value.code == STORE_SEQUENCE_INVALID


def test_foreign_generation_is_refused(tmp_path, seed):
    path = tmp_path / "decisions.jsonl"
    store = A006IdentityDecisionStore(path, seed)
    event = _write_valid_event(path, store)
    event["generation_fingerprint"] = "0" * 64
    path.write_text(json.dumps(event, sort_keys=True) + "\n")
    with pytest.raises(A006ReviewStoreError) as raised:
        store.load()
    assert raised.value.code == STORE_GENERATION_MISMATCH


def test_tampered_expected_state_is_refused(tmp_path, seed):
    path = tmp_path / "decisions.jsonl"
    store = A006IdentityDecisionStore(path, seed)
    event = _write_valid_event(path, store)
    event["expected_status"] = STATUS_CONFIRMED
    path.write_text(json.dumps(event, sort_keys=True) + "\n")
    with pytest.raises(A006ReviewStoreError) as raised:
        store.load()
    assert raised.value.code == STORE_STALE_OR_TAMPERED


def test_tampered_result_is_refused(tmp_path, seed):
    path = tmp_path / "decisions.jsonl"
    store = A006IdentityDecisionStore(path, seed)
    event = _write_valid_event(path, store)
    event["resulting_status"] = STATUS_PROVISIONAL
    path.write_text(json.dumps(event, sort_keys=True) + "\n")
    with pytest.raises(A006ReviewStoreError) as raised:
        store.load()
    assert raised.value.code == STORE_REPLAY_MISMATCH


def test_unknown_match_in_a_log_is_refused(tmp_path, seed):
    path = tmp_path / "decisions.jsonl"
    store = A006IdentityDecisionStore(path, seed)
    event = _write_valid_event(path, store)
    event["match_id"] = "not-a-match"
    path.write_text(json.dumps(event, sort_keys=True) + "\n")
    with pytest.raises(A006ReviewStoreError) as raised:
        store.load()
    assert raised.value.code == STORE_UNKNOWN_MATCH


def test_a_different_review_seed_is_refused(tmp_path, seed, generation):
    path = tmp_path / "decisions.jsonl"
    store = A006IdentityDecisionStore(path, seed)
    _decide(store, B8, ACTION_REJECT)
    changed_seed = dataclasses.replace(seed, notes=seed.notes + ("changed seed",))
    other = A006IdentityDecisionStore(path, changed_seed)
    with pytest.raises(A006ReviewStoreError) as raised:
        other.load()
    assert raised.value.code == STORE_SEED_MISMATCH


def test_a_log_from_the_pre_correction_seed_is_refused(tmp_path, seed):
    """The obsolete B6/B16/C1 seed cannot silently replay onto the corrected seed."""
    path = tmp_path / "decisions.jsonl"
    store = A006IdentityDecisionStore(path, seed)
    event = _write_valid_event(path, store)
    event["seed_fingerprint"] = PRE_CORRECTION_SEED_FINGERPRINT
    path.write_text(json.dumps(event, sort_keys=True) + "\n")
    with pytest.raises(A006ReviewStoreError) as raised:
        store.load()
    assert raised.value.code == STORE_SEED_MISMATCH
    assert PRE_CORRECTION_SEED_FINGERPRINT in raised.value.statement


def test_an_unbound_seed_is_refused(tmp_path, generation):
    unbound = A006IdentityReview(
        matches=(), generation_fingerprint=None, notes=())
    with pytest.raises(A006ReviewStoreError) as raised:
        A006IdentityDecisionStore(tmp_path / "log.jsonl", unbound)
    assert raised.value.code == STORE_SEED_UNBOUND


# ======================================================================================
# 4. The reviewer surface: evidence, directness, contradictions, history, actions.
# ======================================================================================
def test_workflow_view_exposes_evidence_and_conflicts(store):
    view = store.workflow_view()
    proposals = {item["match_id"]: item for item in view["proposals"]}
    b8 = proposals[B8]
    assert b8["status"] == STATUS_AMBIGUOUS
    assert b8["design_side"]["original_mark"] == "B8"
    assert b8["shop_side"]["original_mark"] == "055X"
    assert b8["proposed_corresponding_mark"] == "055X"
    assert b8["inferential_evidence_count"] > 0
    assert b8["direct_evidence_count"] == 0
    assert b8["directness"] == "INFERENTIAL_ONLY"
    assert b8["evidence"]
    assert all("direct_link" in item for item in b8["evidence"])
    assert b8["rationale"] and b8["missing_evidence"]
    assert b8["contradictions"]
    assert b8["confirmation_blocker"] == "CONTRADICTION"
    assert "CONFIRM" not in b8["allowed_actions"]
    assert b8["audit"][0]["action"] == "PROPOSED"

    b6 = proposals[B6]
    assert b6["status"] == STATUS_AMBIGUOUS
    assert b6["contradictions"]
    assert b6["confirmation_blocker"] == "CONTRADICTION"
    assert "CONFIRM" not in b6["allowed_actions"]

    pl032 = proposals[PL032]
    assert pl032["proposed_corresponding_mark"] is None
    assert pl032["missing_evidence"]

    assert view["independent_verification"] is False
    assert view["fabrication_ready"] is False
    assert view["design_generation_impact"] == "NONE"
    assert view["persistence"]["kind"] == "APPEND_ONLY_JSONL"
    assert view["persistence"]["multi_user"] is False
    assert view["persistence"]["production_database"] is False


def test_workflow_view_after_decisions_shows_history(tmp_path, provisional_seed):
    path = tmp_path / "decisions.jsonl"
    store = A006IdentityDecisionStore(path, provisional_seed)
    match_id = "synthetic-provisional"
    _decide(store, match_id, ACTION_CONFIRM, note="Synthetic accepted.")
    _decide(store, match_id, ACTION_DEFER, reviewer="engineer-d", note="Reopened.")
    view = store.workflow_view()
    item = next(item for item in view["proposals"] if item["match_id"] == match_id)
    assert item["status"] == STATUS_AMBIGUOUS
    assert [entry["action"] for entry in item["decision_history"]] == [
        ACTION_CONFIRM, ACTION_DEFER]
    assert [entry["action"] for entry in item["audit"]] == [
        "PROPOSED", "CONFIRMED", "DEFERRED"]
    assert view["decision_count"] == 2


def test_export_contains_workflow_events_and_limitations(tmp_path, provisional_seed):
    path = tmp_path / "decisions.jsonl"
    store = A006IdentityDecisionStore(path, provisional_seed)
    _decide(store, "synthetic-provisional", ACTION_CONFIRM)
    destination = tmp_path / "export.json"
    store.export(destination, exported_on="2026-10-30")
    payload = json.loads(destination.read_text())
    assert payload["schema"] == "steelspec-a006-identity-review-export-1"
    assert payload["workflow"]["decision_count"] == 1
    assert payload["workflow"]["persistence"]["multi_user"] is False
    assert len(payload["events"]) == 1
    assert payload["workflow"]["fabrication_ready"] is False


# ======================================================================================
# 5. Frozen generation invariance and no verification/readiness claim.
# ======================================================================================
def test_decisions_do_not_mutate_the_frozen_generation(
    tmp_path, provisional_seed, generation,
):
    before_mapping = generation.as_mapping()
    before_fingerprint = generation_fingerprint(generation)
    before_rows = generation.schedule.rows
    store = A006IdentityDecisionStore(tmp_path / "decisions.jsonl", provisional_seed)
    _decide(store, "synthetic-provisional", ACTION_CONFIRM)
    _decide(store, CL006, ACTION_REJECT)
    _decide(store, B6, ACTION_DEFER)
    _decide(store, B8, ACTION_CORRECT, corrected_mark="055X-ALT")

    assert generation.as_mapping() == before_mapping
    assert generation_fingerprint(generation) == before_fingerprint
    assert generation.schedule.rows == before_rows
    assert provisional_seed.generation_fingerprint == before_fingerprint
    view = store.workflow_view()
    assert view["design_generation_impact"] == "NONE"
    assert view["independent_verification"] is False
    assert view["fabrication_ready"] is False
    confirmed = [
        item for item in view["proposals"]
        if item["status"] == STATUS_CONFIRMED
    ]
    assert [item["match_id"] for item in confirmed] == ["synthetic-provisional"]


def test_confirmed_does_not_mean_verified(tmp_path, provisional_seed):
    store = A006IdentityDecisionStore(
        tmp_path / "decisions.jsonl", provisional_seed)
    _decide(store, "synthetic-provisional", ACTION_CONFIRM)
    match = store.load().match("synthetic-provisional")
    assert match.engineering_confirmed is True
    assert match.independently_verified is False
    assert match.design_generation_impact == "NONE"
    assert store.workflow_view()["fabrication_ready"] is False


def test_seed_assessments_are_preserved(store):
    statuses = {match.match_id: match.status for match in store.load().matches}
    assert statuses[B8] == STATUS_AMBIGUOUS
    assert statuses[CL006] == STATUS_AMBIGUOUS
    assert statuses[B6] == STATUS_AMBIGUOUS
    assert statuses[PL032] == STATUS_AMBIGUOUS
    assert statuses["a006-id-pl052-unresolved"] == STATUS_AMBIGUOUS
    assert statuses["a006-id-c1-89x6-unresolved"] == STATUS_AMBIGUOUS


def test_provenance_and_original_marks_survive_correction_and_reload(tmp_path, seed):
    path = tmp_path / "decisions.jsonl"
    store = A006IdentityDecisionStore(path, seed)
    _decide(store, B8, ACTION_CORRECT, corrected_mark="055X-ALT")
    reloaded = A006IdentityDecisionStore(path, seed).load()
    match = reloaded.match(B8)
    assert match.original_marks == ("B8", "055X")
    assert match.proposed_corresponding_mark == "055X-ALT"
    assert any(STRUCTURAL.content_sha256 in item for item in match.provenance)
    assert any("a006-comparison-fabs" in item for item in match.provenance)
    audit = match.audit[-1]
    assert audit.action == "CORRECTED"
    assert audit.previous_proposed_mark == "055X"
    assert audit.new_proposed_mark == "055X-ALT"
