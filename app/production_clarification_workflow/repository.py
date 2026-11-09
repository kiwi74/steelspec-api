"""M1.0 — production clarification repository foundation.

The repository is deliberately append-only for decisions/events/reviews/evidence: those
records have no update or delete method. Clarifications and share links expose only the
controlled updates the architecture permits (status/version/current pointers, and
revocation/use of a link).

``InMemoryClarificationRepository`` is the isolated test double. The Supabase adapter is a
thin PostgREST implementation with a lazy client; M1.0 does not apply or exercise it against a
database.
"""
from __future__ import annotations

import dataclasses
import threading
from collections.abc import Mapping, Sequence
from typing import Any, Protocol

from app.production_clarification_workflow.domain import (
    CLARIFICATION_ALREADY_ANSWERED,
    CLARIFICATION_NOT_FOUND,
    SHARE_LINK_REVOKED,
    SHARE_LINK_UNKNOWN,
    SHARE_LINK_USED,
    STATUS_FABRICATOR_REVIEWED,
    VERSION_CONFLICT,
    ClarificationEvent,
    ClarificationEvidence,
    ClarificationRecord,
    ClarificationReview,
    ClarificationWorkflowRefused,
    ShareLink,
    assert_transition,
)
from app.visual_clarification.domain import (
    DecisionRecord,
    IDENTITY_LOCAL_OWNER,
    STATUS_CLOSED,
    STATUS_DRAFT,
    STATUS_READY_TO_SEND,
    STATUS_RESPONSE_RECEIVED,
    STATUS_REVIEW_REQUIRED,
    STATUS_ROUTED_TO_ENGINEER,
    STATUS_SENT,
    STATUS_VIEWED,
)

_ANSWER_REVIEW_STATUSES = (STATUS_RESPONSE_RECEIVED, STATUS_REVIEW_REQUIRED)
_OPEN_RESPONSE_STATUSES = (STATUS_SENT, STATUS_VIEWED, STATUS_ROUTED_TO_ENGINEER)
_SENDABLE_STATUSES = (STATUS_DRAFT, STATUS_READY_TO_SEND, STATUS_ROUTED_TO_ENGINEER)
_CLOSEABLE_STATUSES = (
    STATUS_SENT, STATUS_VIEWED, STATUS_RESPONSE_RECEIVED,
    STATUS_REVIEW_REQUIRED, STATUS_ROUTED_TO_ENGINEER, STATUS_FABRICATOR_REVIEWED,
)


class ClarificationRepository(Protocol):
    def create_clarification(self, record: ClarificationRecord) -> ClarificationRecord: ...
    def get_clarification(self, clarification_id: str) -> ClarificationRecord | None: ...
    def list_clarifications(self, project_id: str) -> tuple[ClarificationRecord, ...]: ...
    def update_clarification(
        self,
        clarification_id: str,
        *,
        expected_version: int,
        status: str,
        updated_at: str,
        current_decision_id: str | None,
        current_review_id: str | None,
        closed_at: str | None,
        conflict_status: str,
    ) -> ClarificationRecord: ...
    def add_evidence(self, evidence: ClarificationEvidence) -> ClarificationEvidence: ...
    def get_evidence(self, clarification_id: str, evidence_id: str) -> ClarificationEvidence | None: ...
    def list_evidence(self, clarification_id: str) -> tuple[ClarificationEvidence, ...]: ...
    def append_decision(self, decision: DecisionRecord) -> DecisionRecord: ...
    def get_decision(self, decision_id: str) -> DecisionRecord | None: ...
    def list_decisions(self, clarification_id: str) -> tuple[DecisionRecord, ...]: ...
    def append_event(self, event: ClarificationEvent) -> ClarificationEvent: ...
    def list_events(self, clarification_id: str) -> tuple[ClarificationEvent, ...]: ...
    def append_review(self, review: ClarificationReview) -> ClarificationReview: ...
    def list_reviews(self, clarification_id: str) -> tuple[ClarificationReview, ...]: ...
    def create_share_link(self, link: ShareLink) -> ShareLink: ...
    def get_share_link(self, token_id: str) -> ShareLink | None: ...
    def get_share_link_by_hash(self, token_hash: str) -> ShareLink | None: ...
    def list_share_links(self, clarification_id: str) -> tuple[ShareLink, ...]: ...
    def mark_share_link_used(self, token_id: str, *, used_at: str) -> ShareLink: ...
    def attach_share_link_decision(
        self, token_id: str, *, response_decision_id: str,
    ) -> ShareLink: ...
    def revoke_share_link(self, token_id: str, *, revoked_at: str) -> ShareLink: ...
    def send_clarification_atomic(
        self, *, link: ShareLink, event: ClarificationEvent, updated_at: str,
    ) -> ShareLink: ...
    def record_response_atomic(
        self, *, decision: DecisionRecord, link_id: str | None, used_at: str,
        new_status: str, conflict_status: str, event: ClarificationEvent,
    ) -> DecisionRecord: ...
    def record_review_atomic(
        self, *, review: ClarificationReview, event: ClarificationEvent,
        updated_at: str,
    ) -> ClarificationReview: ...
    def close_clarification_atomic(
        self, *, clarification_id: str, closed_at: str, event: ClarificationEvent,
    ) -> ClarificationRecord: ...
    def revoke_share_link_atomic(
        self, *, token_id: str, revoked_at: str, event: ClarificationEvent,
    ) -> ShareLink: ...


class InMemoryClarificationRepository:
    """Isolated test double. Append-only records have no mutation method."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._clarifications: dict[str, ClarificationRecord] = {}
        self._evidence: dict[tuple[str, str], ClarificationEvidence] = {}
        self._decisions: dict[str, DecisionRecord] = {}
        self._decision_order: dict[str, list[str]] = {}
        self._events: dict[str, list[ClarificationEvent]] = {}
        self._reviews: dict[str, list[ClarificationReview]] = {}
        self._links: dict[str, ShareLink] = {}

    def create_clarification(self, record: ClarificationRecord) -> ClarificationRecord:
        if record.clarification_id in self._clarifications:
            raise ClarificationWorkflowRefused(
                VERSION_CONFLICT, "a clarification with this id already exists.")
        self._clarifications[record.clarification_id] = record
        return record

    def get_clarification(self, clarification_id: str) -> ClarificationRecord | None:
        return self._clarifications.get(clarification_id)

    def list_clarifications(self, project_id: str) -> tuple[ClarificationRecord, ...]:
        return tuple(
            record for record in self._clarifications.values()
            if record.project_id == project_id
        )

    def update_clarification(
        self,
        clarification_id: str,
        *,
        expected_version: int,
        status: str,
        updated_at: str,
        current_decision_id: str | None,
        current_review_id: str | None,
        closed_at: str | None,
        conflict_status: str,
    ) -> ClarificationRecord:
        record = self._clarifications.get(clarification_id)
        if record is None:
            raise ClarificationWorkflowRefused(
                CLARIFICATION_NOT_FOUND, f"no clarification {clarification_id!r}.")
        if record.version != expected_version:
            raise ClarificationWorkflowRefused(
                VERSION_CONFLICT,
                f"clarification {clarification_id!r} is version {record.version}, "
                f"not {expected_version}.")
        assert_transition(record.status, status)
        updated = dataclasses.replace(
            record,
            status=status,
            version=record.version + 1,
            updated_at=updated_at,
            current_decision_id=current_decision_id,
            current_review_id=current_review_id,
            closed_at=closed_at,
            conflict_status=conflict_status,
        )
        self._clarifications[clarification_id] = updated
        return updated

    def add_evidence(self, evidence: ClarificationEvidence) -> ClarificationEvidence:
        key = (evidence.clarification_id, evidence.evidence_id)
        if key in self._evidence:
            raise ClarificationWorkflowRefused(
                "EVIDENCE_DUPLICATE", "evidence ids must be unique per clarification.")
        self._evidence[key] = evidence
        return evidence

    def get_evidence(self, clarification_id: str, evidence_id: str) -> ClarificationEvidence | None:
        return self._evidence.get((clarification_id, evidence_id))

    def list_evidence(self, clarification_id: str) -> tuple[ClarificationEvidence, ...]:
        return tuple(
            evidence for (cid, _), evidence in self._evidence.items()
            if cid == clarification_id
        )

    def append_decision(self, decision: DecisionRecord) -> DecisionRecord:
        if decision.decision_id in self._decisions:
            raise ClarificationWorkflowRefused(
                "DECISION_DUPLICATE", "decision ids must be unique.")
        self._decisions[decision.decision_id] = decision
        self._decision_order.setdefault(decision.clarification_id, []).append(
            decision.decision_id)
        return decision

    def get_decision(self, decision_id: str) -> DecisionRecord | None:
        return self._decisions.get(decision_id)

    def list_decisions(self, clarification_id: str) -> tuple[DecisionRecord, ...]:
        return tuple(
            self._decisions[decision_id]
            for decision_id in self._decision_order.get(clarification_id, ())
        )

    def append_event(self, event: ClarificationEvent) -> ClarificationEvent:
        self._events.setdefault(event.clarification_id, []).append(event)
        return event

    def list_events(self, clarification_id: str) -> tuple[ClarificationEvent, ...]:
        return tuple(self._events.get(clarification_id, ()))

    def append_review(self, review: ClarificationReview) -> ClarificationReview:
        self._reviews.setdefault(review.clarification_id, []).append(review)
        return review

    def list_reviews(self, clarification_id: str) -> tuple[ClarificationReview, ...]:
        return tuple(self._reviews.get(clarification_id, ()))

    def create_share_link(self, link: ShareLink) -> ShareLink:
        if link.token_id in self._links:
            raise ClarificationWorkflowRefused(
                "SHARE_LINK_DUPLICATE", "share-link ids must be unique.")
        if any(existing.token_hash == link.token_hash for existing in self._links.values()):
            raise ClarificationWorkflowRefused(
                "SHARE_LINK_DUPLICATE", "token hashes must be unique.")
        if any(
            existing.clarification_id == link.clarification_id
            and existing.role == link.role
            and existing.revoked_at is None
            for existing in self._links.values()
        ):
            raise ClarificationWorkflowRefused(
                "SHARE_LINK_ACTIVE_EXISTS",
                "an active link already exists for this clarification and role.")
        self._links[link.token_id] = link
        return link

    def get_share_link(self, token_id: str) -> ShareLink | None:
        return self._links.get(token_id)

    def get_share_link_by_hash(self, token_hash: str) -> ShareLink | None:
        for link in self._links.values():
            if link.token_hash == token_hash:
                return link
        return None

    def list_share_links(self, clarification_id: str) -> tuple[ShareLink, ...]:
        return tuple(
            link for link in self._links.values()
            if link.clarification_id == clarification_id
        )

    def mark_share_link_used(self, token_id: str, *, used_at: str) -> ShareLink:
        link = self._links.get(token_id)
        if link is None:
            raise ClarificationWorkflowRefused(
                SHARE_LINK_UNKNOWN, f"no share link {token_id!r}.")
        if link.revoked_at is not None:
            raise ClarificationWorkflowRefused(
                SHARE_LINK_REVOKED, "the share link was revoked.")
        if link.used_at is not None:
            raise ClarificationWorkflowRefused(
                SHARE_LINK_USED, "the share link already has its one submission.")
        updated = dataclasses.replace(
            link, used_at=used_at, last_used_at=used_at)
        self._links[token_id] = updated
        return updated

    def attach_share_link_decision(
        self, token_id: str, *, response_decision_id: str,
    ) -> ShareLink:
        link = self._links.get(token_id)
        if link is None:
            raise ClarificationWorkflowRefused(
                SHARE_LINK_UNKNOWN, f"no share link {token_id!r}.")
        if link.used_at is None:
            raise ClarificationWorkflowRefused(
                SHARE_LINK_USED, "the link has no recorded submission to attach.")
        if link.response_decision_id is not None:
            if link.response_decision_id == response_decision_id:
                return link
            raise ClarificationWorkflowRefused(
                SHARE_LINK_USED, "the link already names a different decision.")
        updated = dataclasses.replace(
            link, response_decision_id=response_decision_id)
        self._links[token_id] = updated
        return updated

    def revoke_share_link(self, token_id: str, *, revoked_at: str) -> ShareLink:
        link = self._links.get(token_id)
        if link is None:
            raise ClarificationWorkflowRefused(
                SHARE_LINK_UNKNOWN, f"no share link {token_id!r}.")
        if link.revoked_at is not None:
            return link
        updated = dataclasses.replace(link, revoked_at=revoked_at)
        self._links[token_id] = updated
        return updated

    # ------------------------------------------------------------------
    # Atomic operations (the service's only write paths for these lifecycles)
    # ------------------------------------------------------------------
    def send_clarification_atomic(
        self, *, link: ShareLink, event: ClarificationEvent, updated_at: str,
    ) -> ShareLink:
        with self._lock:
            record = self._clarifications.get(link.clarification_id)
            if record is None:
                raise ClarificationWorkflowRefused(
                    CLARIFICATION_NOT_FOUND, "the clarification does not exist.")
            if record.status not in _SENDABLE_STATUSES:
                raise ClarificationWorkflowRefused(
                    "CLARIFICATION_NOT_DRAFT", "the clarification is not sendable.")
            if str(link.project_id) != str(record.project_id):
                raise ClarificationWorkflowRefused(
                    "SHARE_LINK_PROJECT_MISMATCH",
                    "the link project is not the clarification's project.")
            created = self.create_share_link(link)
            self._clarifications[record.clarification_id] = dataclasses.replace(
                record, status=STATUS_SENT, version=record.version + 1,
                updated_at=updated_at)
            self.append_event(event)
            return created

    def record_response_atomic(
        self, *, decision: DecisionRecord, link_id: str | None, used_at: str,
        new_status: str, conflict_status: str, event: ClarificationEvent,
    ) -> DecisionRecord:
        with self._lock:
            record = self._clarifications.get(decision.clarification_id)
            if record is None:
                raise ClarificationWorkflowRefused(
                    CLARIFICATION_NOT_FOUND, "the clarification does not exist.")
            if record.status not in _OPEN_RESPONSE_STATUSES:
                raise ClarificationWorkflowRefused(
                    CLARIFICATION_ALREADY_ANSWERED,
                    "the clarification is not open for a response.")
            if any(
                item.review_status in _ANSWER_REVIEW_STATUSES
                for item in self.list_decisions(record.clarification_id)
            ):
                raise ClarificationWorkflowRefused(
                    CLARIFICATION_ALREADY_ANSWERED,
                    "the clarification already has an accepted response.")
            if decision.decision_id in self._decisions:
                raise ClarificationWorkflowRefused(
                    "DECISION_DUPLICATE", "the decision id already exists.")
            if link_id is not None:
                link = self._links.get(link_id)
                if link is None:
                    raise ClarificationWorkflowRefused(
                        SHARE_LINK_UNKNOWN, "the share link does not exist.")
                if link.clarification_id != record.clarification_id:
                    raise ClarificationWorkflowRefused(
                        "SHARE_LINK_ROLE_MISMATCH",
                        "the link does not belong to this clarification.")
                if link.role not in record.allowed_roles:
                    raise ClarificationWorkflowRefused(
                        "SHARE_LINK_ROLE_MISMATCH",
                        "the link role is not permitted for this clarification.")
                if link.revoked_at is not None:
                    raise ClarificationWorkflowRefused(
                        SHARE_LINK_REVOKED, "the share link was revoked.")
                if link.used_at is not None:
                    raise ClarificationWorkflowRefused(
                        SHARE_LINK_USED, "the share link already has its one submission.")
            elif decision.identity_status != IDENTITY_LOCAL_OWNER:
                raise ClarificationWorkflowRefused(
                    "ROLE_NOT_PERMITTED",
                    "a link response must name its share link.")
            self.append_decision(decision)
            if link_id is not None:
                self.mark_share_link_used(link_id, used_at=used_at)
                self.attach_share_link_decision(
                    link_id, response_decision_id=decision.decision_id)
            self._clarifications[record.clarification_id] = dataclasses.replace(
                record,
                status=new_status,
                version=record.version + 1,
                updated_at=used_at,
                current_decision_id=decision.decision_id,
                conflict_status=conflict_status,
            )
            self.append_event(event)
            return decision

    def record_review_atomic(
        self, *, review: ClarificationReview, event: ClarificationEvent,
        updated_at: str,
    ) -> ClarificationReview:
        with self._lock:
            record = self._clarifications.get(review.clarification_id)
            if record is None:
                raise ClarificationWorkflowRefused(
                    CLARIFICATION_NOT_FOUND, "the clarification does not exist.")
            if record.status not in (STATUS_RESPONSE_RECEIVED, STATUS_REVIEW_REQUIRED):
                raise ClarificationWorkflowRefused(
                    "REVIEW_NOT_AVAILABLE",
                    "the clarification is not awaiting a fabricator review.")
            decision = self._decisions.get(review.decision_id)
            if decision is None or decision.clarification_id != record.clarification_id:
                raise ClarificationWorkflowRefused(
                    "REVIEW_NOT_AVAILABLE",
                    "the review decision does not belong to this clarification.")
            if decision.authority_state != "EXTERNAL_RESPONDENT_UNVERIFIED":
                raise ClarificationWorkflowRefused(
                    "REVIEW_NOT_AVAILABLE",
                    "a sufficiency review applies only to an unverified external response.")
            self.append_review(review)
            self._clarifications[record.clarification_id] = dataclasses.replace(
                record, status=STATUS_FABRICATOR_REVIEWED,
                version=record.version + 1, updated_at=updated_at,
                current_review_id=review.review_id)
            self.append_event(event)
            return review

    def close_clarification_atomic(
        self, *, clarification_id: str, closed_at: str, event: ClarificationEvent,
    ) -> ClarificationRecord:
        with self._lock:
            record = self._clarifications.get(clarification_id)
            if record is None:
                raise ClarificationWorkflowRefused(
                    CLARIFICATION_NOT_FOUND, "the clarification does not exist.")
            if record.status not in _CLOSEABLE_STATUSES:
                raise ClarificationWorkflowRefused(
                    "CLARIFICATION_CLOSED", "the clarification cannot be closed.")
            updated = dataclasses.replace(
                record, status=STATUS_CLOSED, version=record.version + 1,
                updated_at=closed_at, closed_at=closed_at)
            self._clarifications[clarification_id] = updated
            self.append_event(event)
            return updated

    def revoke_share_link_atomic(
        self, *, token_id: str, revoked_at: str, event: ClarificationEvent,
    ) -> ShareLink:
        with self._lock:
            link = self._links.get(token_id)
            if link is None:
                raise ClarificationWorkflowRefused(
                    SHARE_LINK_UNKNOWN, "the share link does not exist.")
            if link.revoked_at is not None:
                return link
            updated = dataclasses.replace(link, revoked_at=revoked_at)
            self._links[token_id] = updated
            self.append_event(event)
            return updated


def _first(data: Any) -> dict[str, Any] | None:
    if isinstance(data, list):
        return data[0] if data else None
    if isinstance(data, dict):
        return data
    return None


def _event_row(event: ClarificationEvent) -> dict[str, Any]:
    return {
        "id": event.event_id,
        "clarification_id": event.clarification_id,
        "at": event.at,
        "status": event.status,
        "actor_role": event.actor_role,
        "actor_identity": event.actor_identity,
        "note": event.note,
    }


def _review_row(review: ClarificationReview) -> dict[str, Any]:
    return {
        "id": review.review_id,
        "clarification_id": review.clarification_id,
        "decision_id": review.decision_id,
        "outcome": review.outcome,
        "note": review.note,
        "actor_role": review.actor_role,
        "actor_identity": review.actor_identity,
        "reviewed_at": review.reviewed_at,
    }


def _link_row(link: ShareLink) -> dict[str, Any]:
    row = link.to_dict()
    row["id"] = row.pop("token_id")
    return row


def _raise_rpc_refusal(error: Exception) -> None:
    message = str(error)
    mapping = (
        ("CLARIFICATION_ALREADY_ANSWERED", CLARIFICATION_ALREADY_ANSWERED),
        ("clarification_decisions_one_answer_per_clarification", CLARIFICATION_ALREADY_ANSWERED),
        ("M1_CLARIFICATION_TRANSITION", "STATUS_TRANSITION_REFUSED"),
        ("parent is RESPONSE_RECEIVED", CLARIFICATION_ALREADY_ANSWERED),
        ("parent is REVIEW_REQUIRED", CLARIFICATION_ALREADY_ANSWERED),
        ("CLARIFICATION_NOT_OPEN", "CLARIFICATION_CLOSED"),
        ("SHARE_LINK_UNKNOWN", SHARE_LINK_UNKNOWN),
        ("SHARE_LINK_REVOKED", SHARE_LINK_REVOKED),
        ("SHARE_LINK_USED", SHARE_LINK_USED),
        ("SHARE_LINK_EXPIRED", "SHARE_LINK_EXPIRED"),
        ("SHARE_LINK_ROLE_MISMATCH", "SHARE_LINK_ROLE_MISMATCH"),
        ("REVIEW_NOT_AVAILABLE", "REVIEW_NOT_AVAILABLE"),
        ("EVIDENCE_", "EVIDENCE_INVALID"),
    )
    for needle, code in mapping:
        if needle in message:
            raise ClarificationWorkflowRefused(code, message) from error


class SupabaseClarificationRepository:
    """Thin PostgREST adapter. The client is imported lazily and is never used in M1.0 tests."""

    def __init__(self, client: Any | None = None) -> None:
        self._client = client

    @property
    def client(self) -> Any:
        if self._client is None:
            from app.supabase_client import supabase

            self._client = supabase
        return self._client

    def create_clarification(self, record: ClarificationRecord) -> ClarificationRecord:
        row = self.client.table("clarifications").insert(
            _clarification_row(record)).execute().data
        return _clarification_from_row(_first(row) or _clarification_row(record))

    def get_clarification(self, clarification_id: str) -> ClarificationRecord | None:
        rows = self.client.table("clarifications").select("*").eq(
            "id", clarification_id).limit(1).execute().data or []
        return _clarification_from_row(rows[0]) if rows else None

    def list_clarifications(self, project_id: str) -> tuple[ClarificationRecord, ...]:
        rows = self.client.table("clarifications").select("*").eq(
            "project_id", project_id).order("created_at").execute().data or []
        return tuple(_clarification_from_row(row) for row in rows)

    def update_clarification(
        self,
        clarification_id: str,
        *,
        expected_version: int,
        status: str,
        updated_at: str,
        current_decision_id: str | None,
        current_review_id: str | None,
        closed_at: str | None,
        conflict_status: str,
    ) -> ClarificationRecord:
        row = {
            "status": status,
            "version": expected_version + 1,
            "updated_at": updated_at,
            "current_decision_id": current_decision_id,
            "current_review_id": current_review_id,
            "closed_at": closed_at,
            "conflict_status": conflict_status,
        }
        data = self.client.table("clarifications").update(row).eq(
            "id", clarification_id).eq("version", expected_version).execute().data
        if not data:
            raise ClarificationWorkflowRefused(
                VERSION_CONFLICT,
                f"clarification {clarification_id!r} is not at version {expected_version}.")
        return _clarification_from_row(data[0])

    def add_evidence(self, evidence: ClarificationEvidence) -> ClarificationEvidence:
        row = self.client.table("clarification_evidence").insert(
            _evidence_row(evidence)).execute().data
        return _evidence_from_row(_first(row) or _evidence_row(evidence))

    def get_evidence(self, clarification_id: str, evidence_id: str) -> ClarificationEvidence | None:
        rows = self.client.table("clarification_evidence").select("*").eq(
            "clarification_id", clarification_id).eq(
            "id", evidence_id).limit(1).execute().data or []
        return _evidence_from_row(rows[0]) if rows else None

    def list_evidence(self, clarification_id: str) -> tuple[ClarificationEvidence, ...]:
        rows = self.client.table("clarification_evidence").select("*").eq(
            "clarification_id", clarification_id).order("created_at").execute().data or []
        return tuple(_evidence_from_row(row) for row in rows)

    def append_decision(self, decision: DecisionRecord) -> DecisionRecord:
        row = self.client.table("clarification_decisions").insert(
            _decision_row(decision)).execute().data
        return _decision_from_row(_first(row) or _decision_row(decision))

    def get_decision(self, decision_id: str) -> DecisionRecord | None:
        rows = self.client.table("clarification_decisions").select("*").eq(
            "id", decision_id).limit(1).execute().data or []
        return _decision_from_row(rows[0]) if rows else None

    def list_decisions(self, clarification_id: str) -> tuple[DecisionRecord, ...]:
        rows = self.client.table("clarification_decisions").select("*").eq(
            "clarification_id", clarification_id).order("decision_time").execute().data or []
        return tuple(_decision_from_row(row) for row in rows)

    def append_event(self, event: ClarificationEvent) -> ClarificationEvent:
        row = {
            "id": event.event_id, "clarification_id": event.clarification_id,
            "at": event.at, "status": event.status, "actor_role": event.actor_role,
            "actor_identity": event.actor_identity, "note": event.note,
        }
        data = self.client.table("clarification_events").insert(row).execute().data
        return ClarificationEvent.from_dict(_first(data) or row)

    def list_events(self, clarification_id: str) -> tuple[ClarificationEvent, ...]:
        rows = self.client.table("clarification_events").select("*").eq(
            "clarification_id", clarification_id).order("at").execute().data or []
        return tuple(ClarificationEvent.from_dict(row) for row in rows)

    def append_review(self, review: ClarificationReview) -> ClarificationReview:
        row = {
            "id": review.review_id, "clarification_id": review.clarification_id,
            "decision_id": review.decision_id, "outcome": review.outcome,
            "note": review.note, "actor_role": review.actor_role,
            "actor_identity": review.actor_identity, "reviewed_at": review.reviewed_at,
        }
        data = self.client.table("clarification_reviews").insert(row).execute().data
        return ClarificationReview.from_dict(_first(data) or row)

    def list_reviews(self, clarification_id: str) -> tuple[ClarificationReview, ...]:
        rows = self.client.table("clarification_reviews").select("*").eq(
            "clarification_id", clarification_id).order("reviewed_at").execute().data or []
        return tuple(ClarificationReview.from_dict(row) for row in rows)

    def create_share_link(self, link: ShareLink) -> ShareLink:
        row = link.to_dict()
        row["id"] = row.pop("token_id")
        data = self.client.table("clarification_share_links").insert(row).execute().data
        return ShareLink.from_dict(_first(data) or row)

    def get_share_link(self, token_id: str) -> ShareLink | None:
        rows = self.client.table("clarification_share_links").select("*").eq(
            "id", token_id).limit(1).execute().data or []
        return ShareLink.from_dict(rows[0]) if rows else None

    def get_share_link_by_hash(self, token_hash: str) -> ShareLink | None:
        rows = self.client.table("clarification_share_links").select("*").eq(
            "token_hash", token_hash).limit(1).execute().data or []
        return ShareLink.from_dict(rows[0]) if rows else None

    def list_share_links(self, clarification_id: str) -> tuple[ShareLink, ...]:
        rows = self.client.table("clarification_share_links").select("*").eq(
            "clarification_id", clarification_id).order("created_at").execute().data or []
        return tuple(ShareLink.from_dict(row) for row in rows)

    def mark_share_link_used(self, token_id: str, *, used_at: str) -> ShareLink:
        data = self.client.table("clarification_share_links").update({
            "used_at": used_at,
            "last_used_at": used_at,
        }).eq("id", token_id).is_("used_at", "null").is_(
            "revoked_at", "null").execute().data
        if not data:
            current = self.get_share_link(token_id)
            if current is None:
                raise ClarificationWorkflowRefused(
                    SHARE_LINK_UNKNOWN, f"no share link {token_id!r}.")
            if current.revoked_at is not None:
                raise ClarificationWorkflowRefused(
                    SHARE_LINK_REVOKED, "the share link was revoked.")
            raise ClarificationWorkflowRefused(
                SHARE_LINK_USED, "the share link already has its one submission.")
        return ShareLink.from_dict(data[0])

    def attach_share_link_decision(
        self, token_id: str, *, response_decision_id: str,
    ) -> ShareLink:
        data = self.client.table("clarification_share_links").update({
            "response_decision_id": response_decision_id,
        }).eq("id", token_id).is_("response_decision_id", "null").execute().data
        if data:
            return ShareLink.from_dict(data[0])
        current = self.get_share_link(token_id)
        if current is None:
            raise ClarificationWorkflowRefused(
                SHARE_LINK_UNKNOWN, f"no share link {token_id!r}.")
        if current.response_decision_id == response_decision_id:
            return current
        raise ClarificationWorkflowRefused(
            SHARE_LINK_USED, "the link already names a different decision.")

    def revoke_share_link(self, token_id: str, *, revoked_at: str) -> ShareLink:
        data = self.client.table("clarification_share_links").update({
            "revoked_at": revoked_at,
        }).eq("id", token_id).is_("revoked_at", "null").execute().data
        if data:
            return ShareLink.from_dict(data[0])
        current = self.get_share_link(token_id)
        if current is None:
            raise ClarificationWorkflowRefused(
                SHARE_LINK_UNKNOWN, f"no share link {token_id!r}.")
        return current

    # ------------------------------------------------------------------
    # Atomic RPCs — the database owns the locks, checks and rollback
    # ------------------------------------------------------------------
    def _rpc(self, name: str, params: dict[str, Any]) -> dict[str, Any]:
        try:
            data = self.client.rpc(name, params).execute().data
        except Exception as error:  # noqa: BLE001 - map the database's named refusals
            _raise_rpc_refusal(error)
            raise
        row = _first(data)
        if row is None:
            raise ClarificationWorkflowRefused(
                "CLARIFICATION_RPC_EMPTY",
                f"the {name} RPC returned no record.")
        return row

    def send_clarification_atomic(
        self, *, link: ShareLink, event: ClarificationEvent, updated_at: str,
    ) -> ShareLink:
        return ShareLink.from_dict(self._rpc("send_clarification", {
            "p_link": _link_row(link),
            "p_event": _event_row(event),
            "p_updated_at": updated_at,
        }))

    def record_response_atomic(
        self, *, decision: DecisionRecord, link_id: str | None, used_at: str,
        new_status: str, conflict_status: str, event: ClarificationEvent,
    ) -> DecisionRecord:
        row = self._rpc("record_clarification_response", {
            "p_decision": _decision_row(decision),
            "p_link_id": link_id,
            "p_used_at": used_at,
            "p_new_status": new_status,
            "p_conflict_status": conflict_status,
            "p_event": _event_row(event),
        })
        return _decision_from_row(row)

    def record_review_atomic(
        self, *, review: ClarificationReview, event: ClarificationEvent,
        updated_at: str,
    ) -> ClarificationReview:
        return ClarificationReview.from_dict(self._rpc(
            "record_clarification_review", {
                "p_review": _review_row(review),
                "p_event": _event_row(event),
                "p_updated_at": updated_at,
            }))

    def close_clarification_atomic(
        self, *, clarification_id: str, closed_at: str, event: ClarificationEvent,
    ) -> ClarificationRecord:
        return _clarification_from_row(self._rpc("close_clarification", {
            "p_clarification_id": clarification_id,
            "p_event": _event_row(event),
            "p_updated_at": closed_at,
        }))

    def revoke_share_link_atomic(
        self, *, token_id: str, revoked_at: str, event: ClarificationEvent,
    ) -> ShareLink:
        return ShareLink.from_dict(self._rpc("revoke_clarification_link", {
            "p_link_id": token_id,
            "p_event": _event_row(event),
            "p_revoked_at": revoked_at,
        }))


# ---------------------------------------------------------------------------
# Row adapters
# ---------------------------------------------------------------------------
def _clarification_row(record: ClarificationRecord) -> dict[str, Any]:
    return {
        "id": record.clarification_id,
        "project_id": record.project_id,
        "subject_key": record.subject_key,
        "category": record.category,
        "component": record.component,
        "title": record.title,
        "question": record.question,
        "why": record.why,
        "interpretation": record.interpretation,
        "information_needed": record.information_needed,
        "downstream_impact": record.downstream_impact,
        "intended_role": record.intended_role,
        "allowed_roles": list(record.allowed_roles),
        "options": [option.to_dict() for option in record.options],
        "status": record.status,
        "version": record.version,
        "source_id": record.source_id,
        "source_sha256": record.source_sha256,
        "revision": record.revision,
        "created_by": record.created_by,
        "created_at": record.created_at,
        "updated_at": record.updated_at,
        "current_decision_id": record.current_decision_id,
        "current_review_id": record.current_review_id,
        "closed_at": record.closed_at,
        "conflict_status": record.conflict_status,
        "fabrication_impact": record.fabrication_impact,
    }


def _clarification_from_row(row: Mapping[str, Any]) -> ClarificationRecord:
    data = dict(row)
    data["clarification_id"] = str(data.get("clarification_id") or data["id"])
    return ClarificationRecord.from_dict(data)


def _evidence_row(evidence: ClarificationEvidence) -> dict[str, Any]:
    row = evidence.to_dict()
    row["id"] = row.pop("evidence_id")
    return row


def _evidence_from_row(row: Mapping[str, Any]) -> ClarificationEvidence:
    data = dict(row)
    data["evidence_id"] = str(data.get("evidence_id") or data["id"])
    return ClarificationEvidence.from_dict(data)


def _decision_row(decision: DecisionRecord) -> dict[str, Any]:
    return {
        "id": decision.decision_id,
        "clarification_id": decision.clarification_id,
        "project_id": decision.project_id,
        "subject_key": decision.subject_key,
        "component": decision.component,
        "chosen_option_id": decision.chosen_option_id,
        "chosen_option_label": decision.chosen_option_label,
        "response_kind": decision.response_kind,
        "free_text": decision.free_text,
        "link_role": decision.respondent_role,
        "respondent_supplied_name": decision.respondent_identity,
        "identity_status": decision.identity_status,
        "authority_state": decision.authority_state,
        "review_status": decision.review_status,
        "approval_status": decision.approval_status,
        "fabrication_authority": decision.fabrication_authority,
        "decision_time": decision.decision_time,
        "question_snapshot": decision.question,
        "options_offered": list(decision.options_offered),
        "evidence_snapshot": [dict(item) for item in decision.evidence_snapshot],
        "source_id": decision.source_id,
        "source_document": decision.source_document,
        "source_sha256": decision.source_sha256 or None,
        "revision": decision.revision,
        "conflict_status": decision.conflict_status,
        "notes": list(decision.notes),
    }


def _decision_from_row(row: dict[str, Any]) -> DecisionRecord:
    return DecisionRecord(
        decision_id=str(row["id"]),
        clarification_id=str(row["clarification_id"]),
        project_id=str(row["project_id"]),
        subject_key=str(row.get("subject_key") or ""),
        component=str(row.get("component") or ""),
        chosen_option_id=str(row["chosen_option_id"]),
        chosen_option_label=str(row.get("chosen_option_label") or ""),
        response_kind=str(row["response_kind"]),
        free_text=str(row.get("free_text") or ""),
        respondent_role=str(row.get("link_role") or ""),
        respondent_identity=str(row.get("respondent_supplied_name") or ""),
        identity_status=str(row.get("identity_status") or ""),
        decision_time=str(row["decision_time"]),
        source_id=str(row.get("source_id") or ""),
        source_document=str(row.get("source_document") or ""),
        source_sha256=str(row.get("source_sha256") or ""),
        revision=str(row.get("revision") or ""),
        evidence_snapshot=tuple(row.get("evidence_snapshot") or ()),
        question=str(row.get("question_snapshot") or ""),
        options_offered=tuple(row.get("options_offered") or ()),
        authority_state=str(row["authority_state"]),
        review_status=str(row.get("review_status") or "RESPONSE_RECEIVED"),
        approval_status=str(row.get("approval_status") or "NOT_AN_APPROVAL"),
        fabrication_authority=str(row.get("fabrication_authority") or "NONE"),
        model_before={},
        model_after={},
        downstream_components_affected=(),
        invalidated_checks=(),
        conflict_status=str(row.get("conflict_status") or "NONE"),
        notes=tuple(row.get("notes") or ()),
    )
