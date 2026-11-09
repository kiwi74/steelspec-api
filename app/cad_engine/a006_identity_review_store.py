"""A006 IDENTITY REVIEW — DURABLE, APPEND-ONLY DECISION WORKFLOW.

WHAT THIS IS
============
The review layer around `a006_identity_matching`. It makes a proposal inspectable and lets
one reviewer record CONFIRM / REJECT / CORRECT / DEFER decisions durably, without a database,
service or migration:

    seed review (frozen generation)
        + append-only JSONL decision log
        ──►  replay  ──►  current review + audit history + workflow view

PERSISTENCE, AND ITS LIMIT
==========================
The log is a single JSONL file. One line is one decision event; a line is never edited or
deleted. Appends take an exclusive `fcntl` lock, write the line with `O_APPEND`, flush and
`fsync`. Reads take a shared lock. Replay validates, in order:

  * the line schema and contiguous sequence;
  * the frozen generation fingerprint;
  * the match id;
  * the status and proposed mark the event says it acted on;
  * the status and proposed mark the event says resulted.

A corrupt trailing record, a gap, a tampered expected state, a different generation, an
unknown match or a refused transition stops the replay; no partial review is presented.

This is DURABLE ON THE REVIEW HOST, single-user, and NOT a multi-user/RLS database. A
database-backed store would need a new table/migration and a production write; that is
explicitly out of this milestone's safe scope.

WHAT THE REVIEWER SEES
======================
`workflow_view()` returns, per proposal: both original marks, both source drawings/pages/
revisions/roles, the proposal and status, every evidence item with its kind, citation,
`direct_link` flag and confirmation-support flag, rationale, contradictions, missing
evidence, direct-vs-inferential counts, confirmation blocker, allowed actions, the match
audit and the persisted decision history.

The workflow NEVER changes the frozen generation or a source label. A CONFIRMED decision is
a human review decision only: `independently_verified` stays False and
`fabrication_ready` stays False.
"""
from __future__ import annotations

import contextlib
import dataclasses
import hashlib
import json
import os
from collections.abc import Iterator, Mapping, Sequence
from pathlib import Path
from typing import Any

try:  # POSIX advisory locking; this repository's review host is macOS/Linux.
    import fcntl
except ImportError:  # pragma: no cover - explicit refusal path
    fcntl = None  # type: ignore[assignment]

from app.cad_engine.a006_identity_matching import (
    A006IdentityReview,
    CrossDrawingMatch,
    IdentityMatchRefused,
    STATUS_AMBIGUOUS,
    STATUS_CONFIRMED,
    STATUS_PROVISIONAL,
    STATUS_REJECTED,
    STATUSES,
    confirmation_blocker,
    confirm_match,
    correct_match,
    defer_match,
    reject_match,
)

__all__ = [
    "DECISION_SCHEMA",
    "WORKFLOW_VIEW_SCHEMA",
    "ACTION_CONFIRM",
    "ACTION_REJECT",
    "ACTION_CORRECT",
    "ACTION_DEFER",
    "ACTIONS",
    "STORE_SEED_UNBOUND",
    "STORE_PATH_INVALID",
    "STORE_LOCK_UNAVAILABLE",
    "STORE_CORRUPT_TRAILING_RECORD",
    "STORE_LINE_INVALID",
    "STORE_SEQUENCE_INVALID",
    "STORE_GENERATION_MISMATCH",
    "STORE_SEED_MISMATCH",
    "STORE_UNKNOWN_MATCH",
    "STORE_STALE_OR_TAMPERED",
    "STORE_REPLAY_REFUSED",
    "STORE_REPLAY_MISMATCH",
    "STORE_ACTION_INVALID",
    "STORE_FIELD_REQUIRED",
    "STORE_CORRECTED_MARK_REQUIRED",
    "A006ReviewStoreError",
    "A006IdentityDecisionStore",
    "seed_review_fingerprint",
]

DECISION_SCHEMA = "steelspec-a006-identity-decision-1"
WORKFLOW_VIEW_SCHEMA = "steelspec-a006-identity-review-workflow-1"

ACTION_CONFIRM = "CONFIRM"
ACTION_REJECT = "REJECT"
ACTION_CORRECT = "CORRECT"
ACTION_DEFER = "DEFER"
ACTIONS = (ACTION_CONFIRM, ACTION_REJECT, ACTION_CORRECT, ACTION_DEFER)

STORE_SEED_UNBOUND = "A006_STORE_SEED_UNBOUND"
STORE_PATH_INVALID = "A006_STORE_PATH_INVALID"
STORE_LOCK_UNAVAILABLE = "A006_STORE_LOCK_UNAVAILABLE"
STORE_CORRUPT_TRAILING_RECORD = "A006_STORE_CORRUPT_TRAILING_RECORD"
STORE_LINE_INVALID = "A006_STORE_LINE_INVALID"
STORE_SEQUENCE_INVALID = "A006_STORE_SEQUENCE_INVALID"
STORE_GENERATION_MISMATCH = "A006_STORE_GENERATION_MISMATCH"
STORE_SEED_MISMATCH = "A006_STORE_SEED_MISMATCH"
STORE_UNKNOWN_MATCH = "A006_STORE_UNKNOWN_MATCH"
STORE_STALE_OR_TAMPERED = "A006_STORE_STALE_OR_TAMPERED"
STORE_REPLAY_REFUSED = "A006_STORE_REPLAY_REFUSED"
STORE_REPLAY_MISMATCH = "A006_STORE_REPLAY_MISMATCH"
STORE_ACTION_INVALID = "A006_STORE_ACTION_INVALID"
STORE_FIELD_REQUIRED = "A006_STORE_FIELD_REQUIRED"
STORE_CORRECTED_MARK_REQUIRED = "A006_STORE_CORRECTED_MARK_REQUIRED"

_REQUIRED_EVENT_FIELDS = (
    "schema", "sequence", "match_id", "action", "reviewer", "recorded_on", "note",
    "corrected_mark", "expected_status", "expected_proposed_mark",
    "resulting_status", "resulting_proposed_mark", "generation_fingerprint",
    "seed_fingerprint",
)


def seed_review_fingerprint(review: A006IdentityReview) -> str:
    """The canonical fingerprint of the REVIEW SEED a decision log was recorded against.

    The generation fingerprint says which schedule was frozen; this says which proposal set,
    evidence and seed audit the reviewer saw. A log from a different seed is refused rather
    than replayed onto different proposals.
    """
    canonical = json.dumps(
        review.as_review_view(), sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


class A006ReviewStoreError(RuntimeError):
    """A log state the workflow will not present as a review, named by its own code."""

    def __init__(self, code: str, statement: str, *, sequence: int | None = None) -> None:
        super().__init__(f"{code}: {statement}")
        self.code = code
        self.statement = statement
        self.sequence = sequence


def _text(value: Any, field: str) -> str:
    if not (isinstance(value, str) and value.strip()):
        raise A006ReviewStoreError(
            STORE_FIELD_REQUIRED, f"{field} must be a non-empty string.")
    return value


def _normalise_action(action: Any) -> str:
    if not isinstance(action, str):
        raise A006ReviewStoreError(
            STORE_ACTION_INVALID, "the review action must be a string.")
    normalised = action.strip().upper()
    if normalised not in ACTIONS:
        raise A006ReviewStoreError(
            STORE_ACTION_INVALID,
            f"action {action!r} is not one of {list(ACTIONS)}.",
        )
    return normalised


def _allowed_actions(match: CrossDrawingMatch) -> tuple[str, ...]:
    """The actions the immutable operations would offer, for the workflow view."""
    if match.status == STATUS_REJECTED:
        return (ACTION_CORRECT, ACTION_DEFER)
    if match.status == STATUS_CONFIRMED:
        return (ACTION_REJECT, ACTION_CORRECT, ACTION_DEFER)
    if confirmation_blocker(match) is None:
        return (ACTION_CONFIRM, ACTION_REJECT, ACTION_CORRECT, ACTION_DEFER)
    return (ACTION_REJECT, ACTION_CORRECT, ACTION_DEFER)


def _evidence_view(match: CrossDrawingMatch) -> dict[str, Any]:
    items = [item.as_mapping() for item in match.evidence]
    direct = [item for item in items if item["direct_link"]]
    inferential = [item for item in items if not item["direct_link"]]
    return {
        "evidence": items,
        "direct_evidence": direct,
        "inferential_evidence": inferential,
        "direct_evidence_count": len(direct),
        "inferential_evidence_count": len(inferential),
        "directness": "DIRECT_REFERENCE_PRESENT" if direct else "INFERENTIAL_ONLY",
    }


def match_workflow_view(
    match: CrossDrawingMatch, *, history: Sequence[Mapping[str, Any]] = (),
) -> dict[str, Any]:
    """One proposal as a reviewer sees it, with evidence and decision history."""
    base = match.as_review_mapping()
    base.update(_evidence_view(match))
    base["allowed_actions"] = list(_allowed_actions(match))
    base["confirmation_blocker"] = confirmation_blocker(match)
    base["decision_history"] = [dict(event) for event in history]
    return base


@dataclasses.dataclass
class A006IdentityDecisionStore:
    """A seed review plus an append-only JSONL decision log.

    The seed must be bound to a frozen generation. The store never mutates it; every
    operation replays the log onto the seed and returns a new review.
    """
    path: Path
    seed_review: A006IdentityReview

    def __post_init__(self) -> None:
        self.path = Path(self.path)
        if not isinstance(self.seed_review, A006IdentityReview):
            raise TypeError("seed_review must be an A006IdentityReview.")
        if self.seed_review.generation_fingerprint is None:
            raise A006ReviewStoreError(
                STORE_SEED_UNBOUND,
                "the review store requires a seed bound to a frozen design generation.",
            )
        if self.path.exists() and self.path.is_dir():
            raise A006ReviewStoreError(
                STORE_PATH_INVALID, f"{self.path} is a directory, not a decision log.")
        self.seed_fingerprint = seed_review_fingerprint(self.seed_review)

    @property
    def lock_path(self) -> Path:
        return self.path.with_name(self.path.name + ".lock")

    @contextlib.contextmanager
    def _locked(self, *, exclusive: bool) -> Iterator[None]:
        if fcntl is None:
            raise A006ReviewStoreError(
                STORE_LOCK_UNAVAILABLE,
                "POSIX advisory locking is unavailable; the review store refuses to "
                "write without a lock.",
            )
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with open(self.lock_path, "a+") as handle:
            fcntl.flock(
                handle.fileno(), fcntl.LOCK_EX if exclusive else fcntl.LOCK_SH)
            try:
                yield
            finally:
                fcntl.flock(handle.fileno(), fcntl.LOCK_UN)

    def _read_events_unlocked(self) -> tuple[dict[str, Any], ...]:
        if not self.path.exists():
            return ()
        data = self.path.read_bytes()
        if not data:
            return ()
        if not data.endswith(b"\n"):
            raise A006ReviewStoreError(
                STORE_CORRUPT_TRAILING_RECORD,
                "the decision log does not end with a complete newline-terminated record; "
                "a partial append is never treated as a decision.",
            )
        events: list[dict[str, Any]] = []
        for index, raw in enumerate(data.splitlines(), start=1):
            try:
                event = json.loads(raw.decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError) as error:
                raise A006ReviewStoreError(
                    STORE_LINE_INVALID,
                    f"decision line {index} is not valid JSON: {error}",
                    sequence=index,
                ) from None
            if not isinstance(event, Mapping):
                raise A006ReviewStoreError(
                    STORE_LINE_INVALID,
                    f"decision line {index} is not a JSON object.",
                    sequence=index,
                )
            self._validate_event(event, index)
            events.append(dict(event))
        return tuple(events)

    def _validate_event(self, event: Mapping[str, Any], index: int) -> None:
        missing = [name for name in _REQUIRED_EVENT_FIELDS if name not in event]
        if missing:
            raise A006ReviewStoreError(
                STORE_LINE_INVALID,
                f"decision line {index} is missing {missing}.",
                sequence=index,
            )
        if event["schema"] != DECISION_SCHEMA:
            raise A006ReviewStoreError(
                STORE_LINE_INVALID,
                f"decision line {index} has schema {event['schema']!r}, not "
                f"{DECISION_SCHEMA!r}.",
                sequence=index,
            )
        sequence = event["sequence"]
        if isinstance(sequence, bool) or not isinstance(sequence, int) or sequence != index:
            raise A006ReviewStoreError(
                STORE_SEQUENCE_INVALID,
                f"decision line {index} carries sequence {sequence!r}; the log must be "
                "contiguous from 1.",
                sequence=index,
            )
        _text(event["match_id"], "match_id")
        _text(event["reviewer"], "reviewer")
        _text(event["recorded_on"], "recorded_on")
        _text(event["note"], "note")
        action = _normalise_action(event["action"])
        if event["generation_fingerprint"] != self.seed_review.generation_fingerprint:
            raise A006ReviewStoreError(
                STORE_GENERATION_MISMATCH,
                f"decision line {index} belongs to generation "
                f"{event['generation_fingerprint']!r}, not the seed's "
                f"{self.seed_review.generation_fingerprint!r}.",
                sequence=index,
            )
        if event["seed_fingerprint"] != self.seed_fingerprint:
            raise A006ReviewStoreError(
                STORE_SEED_MISMATCH,
                f"decision line {index} belongs to review seed "
                f"{event['seed_fingerprint']!r}, not the seed's "
                f"{self.seed_fingerprint!r}.",
                sequence=index,
            )
        for field in ("expected_status", "resulting_status"):
            if event[field] not in STATUSES:
                raise A006ReviewStoreError(
                    STORE_LINE_INVALID,
                    f"decision line {index} has {field}={event[field]!r}, not a status.",
                    sequence=index,
                )
        for field in ("expected_proposed_mark", "resulting_proposed_mark"):
            value = event[field]
            if value is not None and not (isinstance(value, str) and value.strip()):
                raise A006ReviewStoreError(
                    STORE_LINE_INVALID,
                    f"decision line {index} has {field}={value!r}; it must be a string or "
                    "null.",
                    sequence=index,
                )
        corrected = event["corrected_mark"]
        if action == ACTION_CORRECT:
            if not (isinstance(corrected, str) and corrected.strip()):
                raise A006ReviewStoreError(
                    STORE_CORRECTED_MARK_REQUIRED,
                    f"decision line {index} is a correction with no corrected_mark.",
                    sequence=index,
                )
        elif corrected is not None:
            raise A006ReviewStoreError(
                STORE_LINE_INVALID,
                f"decision line {index} carries corrected_mark for {action}; only CORRECT "
                "may carry one.",
                sequence=index,
            )

    def _replay(
        self, seed: A006IdentityReview, events: Sequence[Mapping[str, Any]],
    ) -> A006IdentityReview:
        review = seed
        for event in events:
            sequence = event["sequence"]
            try:
                current = review.match(event["match_id"])
            except KeyError:
                raise A006ReviewStoreError(
                    STORE_UNKNOWN_MATCH,
                    f"decision {sequence} names unknown match {event['match_id']!r}.",
                    sequence=sequence,
                ) from None
            if (current.status != event["expected_status"]
                    or current.proposed_corresponding_mark
                    != event["expected_proposed_mark"]):
                raise A006ReviewStoreError(
                    STORE_STALE_OR_TAMPERED,
                    f"decision {sequence} expects {event['match_id']!r} at "
                    f"{event['expected_status']!r}/{event['expected_proposed_mark']!r}, "
                    f"but replay has {current.status!r}/"
                    f"{current.proposed_corresponding_mark!r}.",
                    sequence=sequence,
                )
            action = event["action"].strip().upper()
            try:
                if action == ACTION_CONFIRM:
                    updated = confirm_match(
                        current, reviewer=event["reviewer"],
                        recorded_on=event["recorded_on"], note=event["note"])
                elif action == ACTION_REJECT:
                    updated = reject_match(
                        current, reviewer=event["reviewer"],
                        recorded_on=event["recorded_on"], note=event["note"])
                elif action == ACTION_CORRECT:
                    updated = correct_match(
                        current, corrected_mark=event["corrected_mark"],
                        reviewer=event["reviewer"],
                        recorded_on=event["recorded_on"], note=event["note"])
                else:
                    updated = defer_match(
                        current, reviewer=event["reviewer"],
                        recorded_on=event["recorded_on"], note=event["note"])
            except IdentityMatchRefused as refused:
                raise A006ReviewStoreError(
                    STORE_REPLAY_REFUSED,
                    f"decision {sequence} cannot be replayed: {refused.code}: "
                    f"{refused.statement}",
                    sequence=sequence,
                ) from None
            if (updated.status != event["resulting_status"]
                    or updated.proposed_corresponding_mark
                    != event["resulting_proposed_mark"]):
                raise A006ReviewStoreError(
                    STORE_REPLAY_MISMATCH,
                    f"decision {sequence} recorded result "
                    f"{event['resulting_status']!r}/"
                    f"{event['resulting_proposed_mark']!r}, but replay produced "
                    f"{updated.status!r}/{updated.proposed_corresponding_mark!r}.",
                    sequence=sequence,
                )
            review = review.with_match(updated)
        return review

    def events(self) -> tuple[dict[str, Any], ...]:
        with self._locked(exclusive=False):
            return self._read_events_unlocked()

    def load(self) -> A006IdentityReview:
        with self._locked(exclusive=False):
            events = self._read_events_unlocked()
            return self._replay(self.seed_review, events)

    def history(self, match_id: str) -> tuple[dict[str, Any], ...]:
        with self._locked(exclusive=False):
            events = self._read_events_unlocked()
            self._replay(self.seed_review, events)
            return tuple(event for event in events if event["match_id"] == match_id)

    def record_decision(
        self,
        match_id: str,
        action: str,
        *,
        reviewer: str,
        recorded_on: str,
        note: str,
        corrected_mark: str | None = None,
    ) -> tuple[A006IdentityReview, dict[str, Any]]:
        """Apply one immutable review operation and append its event, or append nothing."""
        _text(match_id, "match_id")
        _text(reviewer, "reviewer")
        _text(recorded_on, "recorded_on")
        _text(note, "note")
        normalised = _normalise_action(action)
        if normalised == ACTION_CORRECT:
            if not (isinstance(corrected_mark, str) and corrected_mark.strip()):
                raise A006ReviewStoreError(
                    STORE_CORRECTED_MARK_REQUIRED,
                    "a CORRECT decision requires corrected_mark.",
                )
        elif corrected_mark is not None:
            raise A006ReviewStoreError(
                STORE_ACTION_INVALID,
                f"{normalised} does not take corrected_mark.",
            )

        with self._locked(exclusive=True):
            events = self._read_events_unlocked()
            review = self._replay(self.seed_review, events)
            try:
                current = review.match(match_id)
            except KeyError:
                raise A006ReviewStoreError(
                    STORE_UNKNOWN_MATCH, f"no match {match_id!r} in this review.") from None
            # The immutable operation decides; a refusal writes NOTHING.
            if normalised == ACTION_CONFIRM:
                updated = confirm_match(
                    current, reviewer=reviewer, recorded_on=recorded_on, note=note)
            elif normalised == ACTION_REJECT:
                updated = reject_match(
                    current, reviewer=reviewer, recorded_on=recorded_on, note=note)
            elif normalised == ACTION_CORRECT:
                updated = correct_match(
                    current, corrected_mark=corrected_mark, reviewer=reviewer,
                    recorded_on=recorded_on, note=note)
            else:
                updated = defer_match(
                    current, reviewer=reviewer, recorded_on=recorded_on, note=note)

            event = {
                "schema": DECISION_SCHEMA,
                "sequence": len(events) + 1,
                "match_id": match_id,
                "action": normalised,
                "reviewer": reviewer,
                "recorded_on": recorded_on,
                "note": note,
                "corrected_mark": corrected_mark if normalised == ACTION_CORRECT else None,
                "expected_status": current.status,
                "expected_proposed_mark": current.proposed_corresponding_mark,
                "resulting_status": updated.status,
                "resulting_proposed_mark": updated.proposed_corresponding_mark,
                "generation_fingerprint": self.seed_review.generation_fingerprint,
                "seed_fingerprint": self.seed_fingerprint,
            }
            self._validate_event(event, len(events) + 1)
            line = (json.dumps(event, sort_keys=True, separators=(",", ":")) + "\n").encode()
            with open(self.path, "ab") as handle:
                handle.write(line)
                handle.flush()
                os.fsync(handle.fileno())
            return review.with_match(updated), event

    def _workflow_from(
        self, review: A006IdentityReview, events: Sequence[Mapping[str, Any]],
    ) -> dict[str, Any]:
        histories: dict[str, list[dict[str, Any]]] = {}
        for event in events:
            histories.setdefault(event["match_id"], []).append(dict(event))
        proposals = [
            match_workflow_view(match, history=histories.get(match.match_id, ()))
            for match in review.matches
        ]
        counts = {status: len(review.of_status(status)) for status in STATUSES}
        return {
            "schema": WORKFLOW_VIEW_SCHEMA,
            "assembly_reference": "A006",
            "generation_fingerprint": self.seed_review.generation_fingerprint,
            "seed_fingerprint": self.seed_fingerprint,
            "design_generation_impact": "NONE",
            "independent_verification": False,
            "fabrication_ready": False,
            "status_counts": counts,
            "proposal_count": len(proposals),
            "proposals": proposals,
            "decision_count": len(events),
            "persistence": {
                "kind": "APPEND_ONLY_JSONL",
                "path": str(self.path),
                "durable_scope": "LOCAL_REVIEW_HOST_SINGLE_USER",
                "multi_user": False,
                "production_database": False,
                "note": (
                    "Durable on this host under an advisory append lock. It is not a "
                    "multi-user/RLS decision store; a database-backed store would need a "
                    "separately approved migration and production write."
                ),
            },
            "limitations": [
                "Provisional/confirmed matches are not engineering approval or independent "
                "verification.",
                "The frozen design generation is unchanged by every decision.",
                "A CONFIRMED identity does not imply fabrication readiness.",
            ],
        }

    def workflow_view(self) -> dict[str, Any]:
        with self._locked(exclusive=False):
            events = self._read_events_unlocked()
            review = self._replay(self.seed_review, events)
            return self._workflow_from(review, events)

    def export(self, path: str | Path, *, exported_on: str | None = None) -> Path:
        """Write a deterministic JSON snapshot of the workflow view; no decisions change."""
        destination = Path(path)
        destination.parent.mkdir(parents=True, exist_ok=True)
        with self._locked(exclusive=False):
            events = self._read_events_unlocked()
            review = self._replay(self.seed_review, events)
            workflow = self._workflow_from(review, events)
            payload = {
                "schema": "steelspec-a006-identity-review-export-1",
                "exported_on": exported_on,
                "workflow": workflow,
                "events": [dict(event) for event in events],
            }
        destination.write_text(
            json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        return destination
