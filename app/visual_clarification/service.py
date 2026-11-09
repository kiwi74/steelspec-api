"""M1.56H10 — the clarification service.

One local service composes the Sarsfield questions, sends them through local
share links, records one-click responses, updates the preliminary model, routes
referrals, and preserves every decision.

There is no email, no production database, no migration, no deployment and no
fabrication release. A share link is the only thing a recipient needs; it
carries one clarification and one role, and it cannot be used on another
question or elevated by the request.
"""
from __future__ import annotations

import dataclasses
import datetime
import functools
import secrets
import threading
from collections.abc import Callable, Mapping, Sequence
from typing import Any

from app.visual_clarification.domain import (
    APPROVAL_AUTHORITY,
    APPROVAL_NOT_AN_APPROVAL,
    AUTHORITY_CONFLICTED,
    AUTHORITY_ENGINEER_CONFIRMATION,
    AUTHORITY_FABRICATOR_INTERPRETATION,
    AUTHORITY_MISSING,
    AUTHORITY_REFERRAL,
    CATEGORY_2,
    CHECK_BLOCKED,
    Clarification,
    ClarificationRefused,
    DecisionRecord,
    FABRICATION_AUTHORITY_NONE,
    IDENTITY_LOCAL_OWNER,
    IDENTITY_UNVERIFIED_LINK,
    LifecycleEvent,
    ModelFact,
    PROJECT_SARSFIELD,
    READINESS_APPROVED,
    REFERRAL_RESPONSE_KINDS,
    REFUSAL_APPROVAL_NOT_PERMITTED,
    REFUSAL_CLARIFICATION_CLOSED,
    REFUSAL_CLARIFICATION_NOT_EDITABLE,
    REFUSAL_CLARIFICATION_NOT_FOUND,
    REFUSAL_OWNER_CANNOT_ANSWER_ENGINEERING,
    REFUSAL_QUESTION_EMPTY,
    REFUSAL_RESPONSE_TEXT_REQUIRED,
    REFUSAL_ROLE_NOT_PERMITTED,
    REFUSAL_SHARE_TOKEN_CLOSED,
    REFUSAL_SHARE_TOKEN_EXPIRED,
    REFUSAL_SHARE_TOKEN_REVOKED,
    REFUSAL_SHARE_TOKEN_ROLE_MISMATCH,
    REFUSAL_SHARE_TOKEN_UNKNOWN,
    REFUSAL_SOURCE_REVISION_UNCHANGED,
    RESPONSE_ADD_COMMENT,
    RESPONSE_NEED_FURTHER_INFORMATION,
    RESPONSE_REFER_TO_ENGINEER,
    RESPONSE_REJECT_INTERPRETATION,
    ROLE_DESIGNER,
    ROLE_ENGINEER,
    ROLE_FABRICATOR,
    ROLE_LABELS,
    SCHEMA,
    STATUS_ACCEPTED,
    STATUS_CLOSED,
    STATUS_DRAFT,
    STATUS_LABELS,
    STATUS_READY_TO_SEND,
    STATUS_REJECTED,
    STATUS_RESPONSE_RECEIVED,
    STATUS_REVIEW_REQUIRED,
    STATUS_ROUTED_TO_ENGINEER,
    STATUS_SENT,
    STATUS_SUPERSEDED,
    STATUS_VIEWED,
    TERMINAL_STATUSES,
    VERSION,
    ResponseOption,
    authority_label,
    evidence_snapshot,
    readiness_label,
    unique,
)
from app.visual_clarification.evidence import EvidencePack
from app.visual_clarification.model import (
    apply_option_to_model,
    component_snapshot,
    initial_model,
    recompute,
    supersede_decision_in_model,
)
from app.visual_clarification.sarsfield import Blueprint, build_blueprints
from app.visual_clarification.store import SCHEMA as STORE_SCHEMA
from app.visual_clarification.store import Store

__all__ = ["ClarificationService", "ResponseResult", "ShareTokenView"]

PROJECT = {
    "project_id": PROJECT_SARSFIELD,
    "name": "60 Sarsfield Street, Herne Bay",
    "job_number": "38958",
    "description": "Real architectural and structural evidence, local review workspace.",
}


def _serialized(method):
    """Serialize one read-modify-write against the local store."""
    @functools.wraps(method)
    def wrapper(self, *args, **kwargs):
        with self._lock:
            return method(self, *args, **kwargs)
    return wrapper


@dataclasses.dataclass(frozen=True, slots=True)
class ResponseResult:
    clarification: Clarification
    decision: DecisionRecord
    model_before: Mapping[str, Any]
    model_after: Mapping[str, Any]
    invalidated_checks: tuple[str, ...]
    conflict: bool
    share_token: str | None = None
    share_path: str | None = None
    next_clarification_id: str | None = None


@dataclasses.dataclass(frozen=True, slots=True)
class ShareTokenView:
    clarification: Clarification
    role: str
    token_id: str
    recipient_label: str
    expires_at: str


def _iso(moment: datetime.datetime) -> str:
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=datetime.timezone.utc)
    return moment.astimezone(datetime.timezone.utc).isoformat(timespec="seconds")


def _parse(moment: str) -> datetime.datetime:
    parsed = datetime.datetime.fromisoformat(moment)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=datetime.timezone.utc)
    return parsed


class ClarificationService:
    def __init__(self, store: Store, pack: EvidencePack,
                 clock: Callable[[], datetime.datetime] | None = None) -> None:
        self.store = store
        self.pack = pack
        self._lock = threading.RLock()
        self._clock = clock or (lambda: datetime.datetime.now(datetime.timezone.utc))
        self.blueprints = build_blueprints(pack)
        state = store.load()
        if state is None:
            state = self._initial_state()
            self.store.save(state)
        self._validate_state(state)

    # ------------------------------------------------------------------
    # State plumbing
    # ------------------------------------------------------------------
    def _now(self) -> str:
        return _iso(self._clock())

    def _initial_state(self) -> dict[str, Any]:
        now = self._now()
        state: dict[str, Any] = {
            "schema": STORE_SCHEMA,
            "version": VERSION,
            "project_id": PROJECT_SARSFIELD,
            "project": dict(PROJECT),
            "revision": 1,
            "counters": {"clarification": 0, "decision": 0, "token": 0},
            "model": initial_model(PROJECT_SARSFIELD, now).to_dict(),
            "clarifications": {},
            "decisions": {},
            "tokens": {},
            "events": [],
            "source_revisions": {
                source_id: str(source["sha256"])
                for source_id, source in self.pack.sources.items()},
        }
        self._compose_missing(state)
        state["model"] = recompute(
            self._model(state), self._clarifications(state)).to_dict()
        return state

    def _validate_state(self, state: Mapping[str, Any]) -> None:
        if state.get("schema") != STORE_SCHEMA:
            raise ValueError("the local clarification store has an unknown schema")
        if state.get("project_id") != PROJECT_SARSFIELD:
            raise ValueError("the local clarification store belongs to another project")
        if state.get("version") != VERSION:
            raise ValueError(
                f"the local clarification store version {state.get('version')!r} "
                f"is not {VERSION!r}")

    def _load(self) -> dict[str, Any]:
        state = self.store.load()
        if state is None:
            raise ValueError("the local clarification store is missing")
        self._validate_state(state)
        return state

    def _save(self, state: dict[str, Any]) -> None:
        state["revision"] = int(state.get("revision", 0)) + 1
        self.store.save(state)

    def _model(self, state: Mapping[str, Any]):
        from app.visual_clarification.domain import PreliminaryModel
        return PreliminaryModel.from_dict(state["model"])

    def _clarifications(self, state: Mapping[str, Any]) -> dict[str, Clarification]:
        return {cid: Clarification.from_dict(row)
                for cid, row in state["clarifications"].items()}

    def _decisions(self, state: Mapping[str, Any]) -> dict[str, DecisionRecord]:
        return {did: DecisionRecord.from_dict(row)
                for did, row in state["decisions"].items()}

    def _store_clarification(self, state: dict[str, Any],
                             clarification: Clarification) -> None:
        state["clarifications"][clarification.clarification_id] = \
            clarification.to_dict()

    def _store_decision(self, state: dict[str, Any],
                        decision: DecisionRecord) -> None:
        state["decisions"][decision.decision_id] = decision.to_dict()

    def _next(self, state: dict[str, Any], kind: str, prefix: str) -> str:
        counters = state.setdefault("counters", {})
        counters[kind] = int(counters.get(kind, 0)) + 1
        return f"{prefix}-{counters[kind]:04d}"

    def _event(self, status: str, role: str, identity: str,
               note: str) -> LifecycleEvent:
        return LifecycleEvent(at=self._now(), status=status, actor_role=role,
                              actor_identity=identity, note=note)

    def _append_event(self, state: dict[str, Any], clarification: Clarification,
                      status: str, role: str, identity: str, note: str) -> Clarification:
        event = self._event(status, role, identity, note)
        updated = dataclasses.replace(
            clarification, status=status, updated_at=event.at,
            events=clarification.events + (event,))
        state["events"].append(event.to_dict())
        return updated

    # ------------------------------------------------------------------
    # Composition
    # ------------------------------------------------------------------
    def _compose_missing(self, state: dict[str, Any]) -> tuple[str, ...]:
        created: list[str] = []
        existing = self._clarifications(state)
        current_source = {
            bp.subject_key: state.get("source_revisions", {}).get(
                bp.source_id, bp.source_sha256)
            for bp in self.blueprints
        }
        for blueprint in self.blueprints:
            live = [
                clarification for clarification in existing.values()
                if clarification.subject_key == blueprint.subject_key
                and clarification.status != STATUS_SUPERSEDED
            ]
            if live:
                continue
            # If the registered source has moved on, the old evidence pack cannot
            # honestly support a new question. The revision step records that a
            # re-issue is required rather than citing stale crops.
            if current_source.get(blueprint.subject_key) != blueprint.source_sha256:
                continue
            clarification_id = self._next(state, "clarification", "CLR")
            now = self._now()
            event = LifecycleEvent(
                at=now, status=STATUS_DRAFT, actor_role=ROLE_ENGINEER,
                actor_identity="SteelSpec composer",
                note=("Draft prepared from verified Sarsfield evidence; no "
                      "question was sent and no decision was made."))
            clarification = Clarification(
                clarification_id=clarification_id,
                project_id=PROJECT_SARSFIELD,
                subject_key=blueprint.subject_key,
                component=blueprint.component,
                title=blueprint.title,
                question=blueprint.question,
                why=blueprint.why,
                category=blueprint.category,
                intended_role=blueprint.intended_role,
                allowed_roles=blueprint.allowed_roles,
                evidence_ids=blueprint.evidence_ids,
                interpretation=blueprint.interpretation,
                information_needed=blueprint.information_needed,
                options=blueprint.options,
                downstream_impact=blueprint.downstream_impact,
                status=STATUS_DRAFT,
                source_id=blueprint.source_id,
                source_sha256=blueprint.source_sha256,
                revision=blueprint.revision,
                created_at=now,
                updated_at=now,
                events=(event,),
                suggested_option_id=blueprint.suggested_option_id,
                conflict_status=blueprint.conflict_status,
            )
            self._store_clarification(state, clarification)
            existing[clarification_id] = clarification
            created.append(clarification_id)
        return tuple(created)

    @_serialized
    def compose_all(self) -> tuple[Clarification, ...]:
        state = self._load()
        created = self._compose_missing(state)
        state["model"] = recompute(
            self._model(state), self._clarifications(state)).to_dict()
        self._save(state)
        clarifications = self._clarifications(state)
        return tuple(clarifications[cid] for cid in created)

    # ------------------------------------------------------------------
    # Reading
    # ------------------------------------------------------------------
    def overview(self) -> dict[str, Any]:
        state = self._load()
        clarifications = list(self._clarifications(state).values())
        model = self._model(state)
        open_items = [c for c in clarifications if c.status not in TERMINAL_STATUSES]
        counts = {status: 0 for status in STATUS_LABELS}
        for clarification in clarifications:
            counts[clarification.status] = counts.get(clarification.status, 0) + 1
        components = []
        for component_id in ("B6", "B5", "B14", "ST2", "DETAIL31"):
            component = model.components[component_id]
            resolved = sum(1 for check in component.checks
                           if check.state in ("RESOLVED", "NOT_APPLICABLE"))
            components.append({
                "component_id": component.component_id,
                "mark": component.mark,
                "label": component.label,
                "section": component.section,
                "section_authority": component.section_authority,
                "readiness": component.readiness,
                "readiness_label": readiness_label(component.readiness),
                "fabrication_ready": component.fabrication_ready,
                "review_only": component.review_only,
                "checks_resolved": resolved,
                "checks_total": len(component.checks),
                "blockers": list(component.blockers),
                "conflicts": list(component.conflicts),
            })
        return {
            "project": dict(state["project"]),
            "statement": model.statement,
            "counts": counts,
            "open_count": len(open_items),
            "awaiting_fabricator": sum(
                1 for c in open_items if c.intended_role == ROLE_FABRICATOR),
            "awaiting_engineer": sum(
                1 for c in open_items
                if c.intended_role in (ROLE_ENGINEER, ROLE_DESIGNER)),
            "review_required": counts.get(STATUS_REVIEW_REQUIRED, 0),
            "accepted": counts.get(STATUS_ACCEPTED, 0),
            "superseded": counts.get(STATUS_SUPERSEDED, 0),
            "fabrication_released": sum(
                1 for component in model.components.values()
                if component.fabrication_ready),
            "components": components,
            "resolved_items": [item.to_dict() for item in model.resolved_items],
            "current_clarification_id": self._next_question_id(state),
            "clarifications": [self._summary(c) for c in clarifications],
            "updated_at": model.updated_at,
            "source_revisions": dict(state.get("source_revisions") or {}),
        }

    def _summary(self, clarification: Clarification) -> dict[str, Any]:
        return {
            "clarification_id": clarification.clarification_id,
            "component": clarification.component,
            "title": clarification.title,
            "category": clarification.category,
            "intended_role": clarification.intended_role,
            "intended_role_label": ROLE_LABELS.get(
                clarification.intended_role, clarification.intended_role),
            "status": clarification.status,
            "status_label": STATUS_LABELS.get(clarification.status,
                                              clarification.status),
            "conflict_status": clarification.conflict_status,
            "created_at": clarification.created_at,
            "updated_at": clarification.updated_at,
            "decision_count": len(clarification.decision_ids),
            "fabrication_impact": clarification.fabrication_impact,
        }

    def _next_question_id(self, state: Mapping[str, Any]) -> str | None:
        """The next question the LOCAL OWNER can act on.

        A question routed to an engineer/designer, or one in REVIEW_REQUIRED,
        is not the owner's to answer. It remains in the record list and can be
        re-issued or escalated from its history page.
        """
        open_items = [
            clarification for clarification in self._clarifications(state).values()
            if clarification.status not in TERMINAL_STATUSES
        ]
        actionable = [
            clarification for clarification in open_items
            if clarification.status in (STATUS_DRAFT, STATUS_READY_TO_SEND)
            or (clarification.status in (STATUS_SENT, STATUS_VIEWED)
                and clarification.intended_role == ROLE_FABRICATOR)
        ]
        actionable.sort(key=lambda c: c.clarification_id)
        return actionable[0].clarification_id if actionable else None

    def list_clarifications(self) -> tuple[Clarification, ...]:
        state = self._load()
        return tuple(sorted(self._clarifications(state).values(),
                            key=lambda c: c.clarification_id))

    def get_clarification(self, clarification_id: str) -> Clarification:
        state = self._load()
        row = state["clarifications"].get(clarification_id)
        if row is None:
            raise ClarificationRefused(
                REFUSAL_CLARIFICATION_NOT_FOUND,
                f"no clarification {clarification_id!r} in this project.")
        return Clarification.from_dict(row)

    def evidence(self, clarification_id: str):
        clarification = self.get_clarification(clarification_id)
        return self.pack.refs(clarification.evidence_ids)

    def decisions(self, clarification_id: str) -> tuple[DecisionRecord, ...]:
        state = self._load()
        clarification = self.get_clarification(clarification_id)
        records = self._decisions(state)
        return tuple(records[did] for did in clarification.decision_ids
                     if did in records)

    def all_decisions(self) -> tuple[DecisionRecord, ...]:
        state = self._load()
        return tuple(sorted(self._decisions(state).values(),
                            key=lambda d: d.decision_id))

    def get_decision(self, decision_id: str) -> DecisionRecord:
        state = self._load()
        row = state["decisions"].get(decision_id)
        if row is None:
            raise ClarificationRefused(
                REFUSAL_CLARIFICATION_NOT_FOUND,
                f"no decision {decision_id!r} in this project.")
        return DecisionRecord.from_dict(row)

    def decisions_for_component(self, component: str) -> tuple[DecisionRecord, ...]:
        return tuple(decision for decision in self.all_decisions()
                     if decision.component == component)

    # ------------------------------------------------------------------
    # Draft editing and sending
    # ------------------------------------------------------------------
    @_serialized
    def edit_question(self, clarification_id: str, question: str,
                      why: str | None = None,
                      information_needed: str | None = None) -> Clarification:
        state = self._load()
        clarification = self.get_clarification(clarification_id)
        if clarification.status not in (STATUS_DRAFT, STATUS_READY_TO_SEND):
            raise ClarificationRefused(
                REFUSAL_CLARIFICATION_NOT_EDITABLE,
                "only a draft or ready-to-send clarification can be edited; "
                "a sent question is part of the record.")
        question = (question or "").strip()
        if not question:
            raise ClarificationRefused(
                REFUSAL_QUESTION_EMPTY, "the clarification question cannot be empty.")
        if why is not None:
            why = why.strip()
        if information_needed is not None:
            information_needed = information_needed.strip()
        updated = dataclasses.replace(
            clarification, question=question,
            why=why if why is not None else clarification.why,
            information_needed=(information_needed
                                if information_needed is not None
                                else clarification.information_needed),
            updated_at=self._now())
        updated = self._append_event(
            state, updated, updated.status, ROLE_ENGINEER,
            "Local project owner",
            "Question wording edited before sending; evidence and options unchanged.")
        self._store_clarification(state, updated)
        self._save(state)
        return updated

    @_serialized
    def mark_ready(self, clarification_id: str) -> Clarification:
        state = self._load()
        clarification = self.get_clarification(clarification_id)
        if clarification.status != STATUS_DRAFT:
            raise ClarificationRefused(
                REFUSAL_CLARIFICATION_NOT_EDITABLE,
                "only a draft can be marked ready to send.")
        updated = self._append_event(
            state, clarification, STATUS_READY_TO_SEND, ROLE_ENGINEER,
            "Local project owner", "Draft marked ready to send; still not sent.")
        self._store_clarification(state, updated)
        self._save(state)
        return updated

    def _issue_token(self, state: dict[str, Any], clarification: Clarification,
                     role: str, recipient_label: str,
                     expires_in_seconds: int) -> tuple[str, str, str]:
        token_id = self._next(state, "token", "TOK")
        plaintext = secrets.token_urlsafe(32)
        now = self._clock()
        expires = now + datetime.timedelta(seconds=expires_in_seconds)
        state["tokens"][token_id] = {
            "token_id": token_id,
            "token_hash": Store.token_hash(plaintext),
            "clarification_id": clarification.clarification_id,
            "role": role,
            "recipient_label": recipient_label,
            "created_at": _iso(now),
            "expires_at": _iso(expires),
            "revoked_at": None,
            "permissions": ["VIEW", "RESPOND"],
        }
        return token_id, plaintext, f"/share/{plaintext}"

    def _revoke_tokens(self, state: dict[str, Any],
                       clarification: Clarification) -> Clarification:
        now = self._now()
        for token_id in clarification.token_ids:
            token = state["tokens"].get(token_id)
            if token is not None and not token.get("revoked_at"):
                token["revoked_at"] = now
        return clarification

    def _view_only_tokens(self, clarification: Clarification,
                          state: dict[str, Any]) -> Clarification:
        """Keep the record viewable from an old link but not answerable."""
        for token_id in clarification.token_ids:
            token = state["tokens"].get(token_id)
            if token is not None and not token.get("revoked_at"):
                token["permissions"] = ["VIEW"]
        return clarification

    @_serialized
    def send(self, clarification_id: str, recipient_label: str = "",
             expires_in_seconds: int = 7 * 24 * 3600) -> tuple[Clarification, str, str]:
        state = self._load()
        clarification = self.get_clarification(clarification_id)
        if clarification.status not in (STATUS_DRAFT, STATUS_READY_TO_SEND):
            raise ClarificationRefused(
                REFUSAL_CLARIFICATION_NOT_EDITABLE,
                "only a draft or ready-to-send clarification can be sent.")
        token_id, plaintext, path = self._issue_token(
            state, clarification, clarification.intended_role,
            recipient_label, expires_in_seconds)
        updated = dataclasses.replace(
            clarification, status=STATUS_SENT,
            token_ids=clarification.token_ids + (token_id,),
            updated_at=self._now())
        updated = self._append_event(
            state, updated, STATUS_SENT, ROLE_ENGINEER, "Local project owner",
            ("Local share link issued for "
             f"{ROLE_LABELS.get(clarification.intended_role)}. No email or "
             "external message was sent."))
        self._store_clarification(state, updated)
        self._save(state)
        return updated, plaintext, path

    @_serialized
    def reissue_link(self, clarification_id: str,
                     expires_in_seconds: int = 7 * 24 * 3600) -> tuple[Clarification, str, str]:
        state = self._load()
        clarification = self.get_clarification(clarification_id)
        if clarification.status in TERMINAL_STATUSES:
            raise ClarificationRefused(
                REFUSAL_CLARIFICATION_CLOSED,
                "a closed clarification cannot issue a new link.")
        if clarification.status not in (STATUS_SENT, STATUS_VIEWED,
                                        STATUS_ROUTED_TO_ENGINEER):
            raise ClarificationRefused(
                REFUSAL_CLARIFICATION_NOT_EDITABLE,
                "only a question that has already been sent can be re-issued; "
                "use send for a draft.")
        clarification = self._view_only_tokens(clarification, state)
        token_id, plaintext, path = self._issue_token(
            state, clarification, clarification.intended_role,
            "", expires_in_seconds)
        updated = dataclasses.replace(
            clarification,
            token_ids=clarification.token_ids + (token_id,),
            updated_at=self._now())
        updated = self._append_event(
            state, updated, updated.status, ROLE_ENGINEER, "Local project owner",
            "A new local share link was issued; earlier links were revoked.")
        self._store_clarification(state, updated)
        self._save(state)
        return updated, plaintext, path

    @_serialized
    def revoke_token(self, token_id: str) -> None:
        state = self._load()
        token = state["tokens"].get(token_id)
        if token is None:
            raise ClarificationRefused(
                REFUSAL_SHARE_TOKEN_UNKNOWN, f"no token {token_id!r}.")
        token["revoked_at"] = self._now()
        self._save(state)

    # ------------------------------------------------------------------
    # Share-link access
    # ------------------------------------------------------------------
    def _resolve_token(self, state: Mapping[str, Any], token: str,
                       allow_closed: bool = False,
                       require_respond: bool = False
                       ) -> tuple[dict[str, Any], Clarification]:
        match: dict[str, Any] | None = None
        for row in state["tokens"].values():
            if Store.token_matches(token, str(row.get("token_hash") or "")):
                match = row
                break
        if match is None:
            raise ClarificationRefused(
                REFUSAL_SHARE_TOKEN_UNKNOWN,
                "this share link is not recognised.")
        if match.get("revoked_at"):
            raise ClarificationRefused(
                REFUSAL_SHARE_TOKEN_REVOKED,
                "this share link has been revoked.")
        if _parse(str(match["expires_at"])) <= self._clock():
            raise ClarificationRefused(
                REFUSAL_SHARE_TOKEN_EXPIRED,
                "this share link has expired.")
        row = state["clarifications"].get(match["clarification_id"])
        if row is None:
            raise ClarificationRefused(
                REFUSAL_SHARE_TOKEN_UNKNOWN,
                "the clarification behind this link no longer exists.")
        clarification = Clarification.from_dict(row)
        response_closed = (
            clarification.status in TERMINAL_STATUSES
            or clarification.status == STATUS_REVIEW_REQUIRED)
        if response_closed and not allow_closed:
            raise ClarificationRefused(
                REFUSAL_SHARE_TOKEN_CLOSED,
                f"this clarification is {clarification.status}; the link cannot respond.")
        if match["role"] not in clarification.allowed_roles:
            raise ClarificationRefused(
                REFUSAL_SHARE_TOKEN_ROLE_MISMATCH,
                "this link's role is not permitted to answer this clarification.")
        if require_respond and "RESPOND" not in (match.get("permissions") or []):
            raise ClarificationRefused(
                REFUSAL_SHARE_TOKEN_CLOSED,
                "this link can view the record but can no longer respond.")
        return match, clarification

    @_serialized
    def share_view(self, token: str) -> ShareTokenView:
        state = self._load()
        match, clarification = self._resolve_token(
            state, token, allow_closed=True)
        if clarification.status == STATUS_SENT:
            updated = self._append_event(
                state, clarification, STATUS_VIEWED, match["role"],
                match.get("recipient_label") or "Share-link holder",
                "Clarification opened through its local share link.")
            self._store_clarification(state, updated)
            self._save(state)
            clarification = updated
        return ShareTokenView(
            clarification=clarification, role=str(match["role"]),
            token_id=str(match["token_id"]),
            recipient_label=str(match.get("recipient_label") or ""),
            expires_at=str(match["expires_at"]))

    def share_evidence(self, token: str):
        view = self.share_view(token)
        return self.pack.refs(view.clarification.evidence_ids)

    def share_history(self, token: str) -> tuple[DecisionRecord, ...]:
        view = self.share_view(token)
        return self.decisions(view.clarification.clarification_id)

    # ------------------------------------------------------------------
    # Responses
    # ------------------------------------------------------------------
    @_serialized
    def respond_as_owner(self, clarification_id: str, option_id: str,
                         free_text: str = "",
                         respondent_name: str = "Local project owner") -> ResponseResult:
        state = self._load()
        clarification = self.get_clarification(clarification_id)
        if clarification.intended_role != ROLE_FABRICATOR:
            raise ClarificationRefused(
                REFUSAL_OWNER_CANNOT_ANSWER_ENGINEERING,
                ("this question is routed to "
                 f"{ROLE_LABELS.get(clarification.intended_role)}; the local "
                 "owner cannot answer it in that role. Send the share link."))
        return self._respond(
            state, clarification, option_id, ROLE_FABRICATOR,
            respondent_name, IDENTITY_LOCAL_OWNER, free_text)

    @_serialized
    def respond_with_token(self, token: str, option_id: str,
                           free_text: str = "", respondent_name: str = ""
                           ) -> ResponseResult:
        state = self._load()
        match, clarification = self._resolve_token(
            state, token, allow_closed=False, require_respond=True)
        identity = (respondent_name.strip() or
                    str(match.get("recipient_label") or "").strip() or
                    "Anonymous share-link holder")
        return self._respond(
            state, clarification, option_id, str(match["role"]), identity,
            IDENTITY_UNVERIFIED_LINK, free_text)

    def _respond(self, state: dict[str, Any], clarification: Clarification,
                 option_id: str, role: str, identity: str,
                 identity_status: str, free_text: str) -> ResponseResult:
        clarification = self.get_clarification(clarification.clarification_id)
        if clarification.status in TERMINAL_STATUSES or \
                clarification.status == STATUS_REVIEW_REQUIRED:
            raise ClarificationRefused(
                REFUSAL_CLARIFICATION_CLOSED,
                f"{clarification.clarification_id} is already {clarification.status}.")
        if role not in clarification.allowed_roles:
            raise ClarificationRefused(
                REFUSAL_ROLE_NOT_PERMITTED,
                f"role {role!r} is not permitted to answer this clarification.")
        option = clarification.option(option_id)
        # The same alternatives carry the authority of the person answering them.
        # An engineer answering a referred physical-arrangement question makes an
        # ENGINEER_CONFIRMATION, never a fabricator interpretation.
        effective_option = option
        upgraded_from_fabricator = (
            role == ROLE_ENGINEER
            and option.authority_state == AUTHORITY_FABRICATOR_INTERPRETATION)
        if upgraded_from_fabricator:
            effective_option = dataclasses.replace(
                option, authority_state=AUTHORITY_ENGINEER_CONFIRMATION)
        if effective_option.authority_state == APPROVAL_AUTHORITY:
            raise ClarificationRefused(
                REFUSAL_APPROVAL_NOT_PERMITTED,
                "no clarification response can record a formal engineering approval.")
        if role == ROLE_FABRICATOR and \
                effective_option.authority_state == AUTHORITY_ENGINEER_CONFIRMATION:
            raise ClarificationRefused(
                REFUSAL_ROLE_NOT_PERMITTED,
                "a fabricator response cannot carry engineer authority.")
        if role == ROLE_DESIGNER and \
                effective_option.authority_state == AUTHORITY_FABRICATOR_INTERPRETATION:
            raise ClarificationRefused(
                REFUSAL_ROLE_NOT_PERMITTED,
                "a designer response cannot be recorded as a fabricator interpretation.")
        if role == ROLE_ENGINEER and (
                option.is_not_sure or option.refers_to_role == ROLE_ENGINEER):
            raise ClarificationRefused(
                REFUSAL_ROLE_NOT_PERMITTED,
                "this question is already with an engineer; answer it or ask "
                "for further information.")
        free_text = (free_text or "").strip()
        if option.requires_free_text and not free_text:
            raise ClarificationRefused(
                REFUSAL_RESPONSE_TEXT_REQUIRED,
                "this answer requires a written response; state it in the comment.")

        now = self._now()
        model = self._model(state)
        component_before = component_snapshot(model.components[clarification.component])
        evidence = self.pack.refs(clarification.evidence_ids)
        decision_id = self._next(state, "decision", "DEC")

        conflict = bool(effective_option.conflicts_with_evidence)
        is_referral = bool(
            effective_option.response_kind in REFERRAL_RESPONSE_KINDS
            or effective_option.requires_engineer_referral
            or effective_option.is_not_sure)
        is_rejection = effective_option.response_kind == RESPONSE_REJECT_INTERPRETATION
        is_need_info = effective_option.response_kind == RESPONSE_NEED_FURTHER_INFORMATION
        comment_only = (effective_option.response_kind == RESPONSE_ADD_COMMENT
                        and not effective_option.applies_value)

        if conflict:
            status = STATUS_REVIEW_REQUIRED
            decision_authority = AUTHORITY_CONFLICTED
            review_status = STATUS_REVIEW_REQUIRED
        elif is_referral:
            status = STATUS_ROUTED_TO_ENGINEER
            decision_authority = AUTHORITY_REFERRAL
            review_status = STATUS_ROUTED_TO_ENGINEER
        elif is_rejection:
            status = STATUS_REJECTED
            decision_authority = AUTHORITY_REFERRAL
            review_status = STATUS_REJECTED
        elif is_need_info or comment_only:
            status = STATUS_REVIEW_REQUIRED
            decision_authority = AUTHORITY_REFERRAL
            review_status = STATUS_REVIEW_REQUIRED
        else:
            status = STATUS_ACCEPTED
            decision_authority = effective_option.authority_state
            review_status = STATUS_ACCEPTED

        invalidated: tuple[str, ...] = ()
        model_after = component_before
        conflict_text = ""
        if status == STATUS_ACCEPTED:
            model, _before, model_after, invalidated = apply_option_to_model(
                model, clarification, effective_option, decision_id, now)
        elif conflict:
            conflict_text = (
                f"{clarification.component}: the recorded response "
                f"{effective_option.label!r} conflicts with printed evidence "
                f"({', '.join(effective_option.conflicts_with_evidence)}). Both values "
                "are preserved; the assignment is not applied.")
            component = model.components[clarification.component]
            updated_component = dataclasses.replace(
                component, conflicts=unique(component.conflicts + (conflict_text,)))
            components = dict(model.components)
            components[clarification.component] = updated_component
            model = dataclasses.replace(model, components=components, updated_at=now)
            model_after = component_snapshot(updated_component)

        decision = DecisionRecord(
            decision_id=decision_id,
            clarification_id=clarification.clarification_id,
            project_id=clarification.project_id,
            subject_key=clarification.subject_key,
            component=clarification.component,
            chosen_option_id=effective_option.option_id,
            chosen_option_label=effective_option.label,
            response_kind=effective_option.response_kind,
            free_text=free_text,
            respondent_role=role,
            respondent_identity=identity,
            identity_status=identity_status,
            decision_time=now,
            source_id=clarification.source_id,
            source_document=evidence[0].document_name if evidence else "",
            source_sha256=clarification.source_sha256,
            revision=clarification.revision,
            evidence_snapshot=evidence_snapshot(evidence),
            question=clarification.question,
            options_offered=tuple(
                item.option_id for item in clarification.options
                if not (role == ROLE_ENGINEER
                        and (item.is_not_sure
                             or item.refers_to_role == ROLE_ENGINEER))),
            authority_state=decision_authority,
            review_status=review_status,
            approval_status=APPROVAL_NOT_AN_APPROVAL,
            fabrication_authority=FABRICATION_AUTHORITY_NONE,
            model_before=component_before,
            model_after=model_after,
            downstream_components_affected=(clarification.component,),
            invalidated_checks=invalidated,
            conflict_status=("PRINTED_EVIDENCE_DISAGREES" if conflict else "NONE"),
            notes=tuple(filter(None, (
                "Preliminary-model update only; this is not a formal engineering "
                "approval and grants no fabrication authority.",
                conflict_text,
                "Referral recorded; the same evidence is routed to the target "
                "role instead of creating a duplicate question." if is_referral else "",
            ))),
        )
        self._store_decision(state, decision)

        updated = dataclasses.replace(
            clarification, status=status, updated_at=now,
            decision_ids=clarification.decision_ids + (decision_id,),
            conflict_status=decision.conflict_status)
        if conflict:
            updated = dataclasses.replace(updated, fabrication_impact="CONFLICT_ESCALATED")
        share_token = None
        share_path = None
        if is_referral:
            target_role = effective_option.refers_to_role or ROLE_ENGINEER
            updated = self._view_only_tokens(updated, state)
            updated = dataclasses.replace(
                updated, intended_role=target_role,
                allowed_roles=unique(updated.allowed_roles + (target_role,)),
                escalated_from_role=updated.escalated_from_role or role)
            token_id, plaintext, path = self._issue_token(
                state, updated, target_role, "", 7 * 24 * 3600)
            updated = dataclasses.replace(
                updated, token_ids=updated.token_ids + (token_id,))
            share_token = plaintext
            share_path = path
            event_note = (
                f"Routed to {ROLE_LABELS.get(target_role, target_role)}; a new "
                "local link was issued and the earlier link was revoked.")
        elif conflict:
            event_note = (
                "Response conflicts with printed evidence; both values preserved "
                "and the component is marked CONFLICTED. No value was applied.")
        else:
            event_note = (
                f"Response recorded as {authority_label(decision_authority)}; "
                "preliminary model updated without approval.")
        updated = self._append_event(
            state, updated, status, role, identity, event_note)
        self._store_clarification(state, updated)

        state["model"] = recompute(
            model, self._clarifications(state)).to_dict()
        model_final = self._model(state)
        # The decision record carries the FINAL component snapshot, not the
        # intermediate model produced before the other open questions were
        # recomputed.
        decision = dataclasses.replace(
            decision,
            model_after=component_snapshot(
                model_final.components[clarification.component]))
        self._store_decision(state, decision)
        self._save(state)
        return ResponseResult(
            clarification=updated,
            decision=decision,
            model_before=component_before,
            model_after=component_snapshot(
                model_final.components[clarification.component]),
            invalidated_checks=invalidated,
            conflict=conflict,
            share_token=share_token,
            share_path=share_path,
            next_clarification_id=self._next_question_id(state),
        )

    # ------------------------------------------------------------------
    # Escalation and revision
    # ------------------------------------------------------------------
    @_serialized
    def escalate(self, clarification_id: str, reason: str = "",
                 target_role: str = ROLE_ENGINEER) -> tuple[Clarification, str, str]:
        if target_role not in (ROLE_ENGINEER, ROLE_DESIGNER):
            raise ClarificationRefused(
                REFUSAL_ROLE_NOT_PERMITTED,
                "a clarification can only be routed to an engineer or designer.")
        state = self._load()
        clarification = self.get_clarification(clarification_id)
        if clarification.status in TERMINAL_STATUSES:
            raise ClarificationRefused(
                REFUSAL_CLARIFICATION_CLOSED,
                "a closed clarification cannot be escalated.")
        clarification = self._view_only_tokens(clarification, state)
        updated = dataclasses.replace(
            clarification, intended_role=target_role,
            allowed_roles=unique(clarification.allowed_roles + (target_role,)),
            escalated_from_role=clarification.escalated_from_role
            or clarification.intended_role,
            status=STATUS_ROUTED_TO_ENGINEER, updated_at=self._now())
        token_id, plaintext, path = self._issue_token(
            state, updated, target_role, "", 7 * 24 * 3600)
        updated = dataclasses.replace(
            updated, token_ids=updated.token_ids + (token_id,))
        updated = self._append_event(
            state, updated, STATUS_ROUTED_TO_ENGINEER, ROLE_ENGINEER,
            "Local project owner",
            reason.strip() or
            f"Routed to {ROLE_LABELS.get(target_role)}; a local link was issued.")
        self._store_clarification(state, updated)
        state["model"] = recompute(
            self._model(state), self._clarifications(state)).to_dict()
        self._save(state)
        return updated, plaintext, path

    @_serialized
    def supersede_for_revision(self, source_id: str, new_sha256: str,
                               note: str = "") -> dict[str, Any]:
        state = self._load()
        current = str((state.get("source_revisions") or {}).get(source_id, ""))
        new_sha256 = (new_sha256 or "").strip()
        if not new_sha256:
            raise ValueError("a source revision needs the new source SHA-256")
        if new_sha256 == current:
            raise ClarificationRefused(
                REFUSAL_SOURCE_REVISION_UNCHANGED,
                "the named source already has that SHA-256.")
        decisions = self._decisions(state)
        clarifications = self._clarifications(state)
        superseded: list[str] = []
        decisions_superseded: list[str] = []
        model = self._model(state)
        for clarification in clarifications.values():
            if clarification.source_id != source_id:
                continue
            if clarification.source_sha256 != current:
                continue
            if clarification.status == STATUS_SUPERSEDED:
                continue
            updated = self._revoke_tokens(state, clarification)
            updated = dataclasses.replace(
                updated, status=STATUS_SUPERSEDED, updated_at=self._now(),
                fabrication_impact="SUPERSEDED_REISSUE_REQUIRED")
            updated = self._append_event(
                state, updated, STATUS_SUPERSEDED, ROLE_ENGINEER,
                "Local project owner",
                note.strip() or (
                    f"Source {source_id} changed from {current[:12]} to "
                    f"{new_sha256[:12]}. The decision is preserved; the question "
                    "must be re-issued from the new revision's evidence."))
            self._store_clarification(state, updated)
            superseded.append(updated.clarification_id)
            for decision_id in updated.decision_ids:
                decision = decisions.get(decision_id)
                if decision is None:
                    continue
                model, changed = supersede_decision_in_model(
                    model, updated.component, decision_id, self._now())
                if changed:
                    decisions_superseded.append(decision_id)
                    replacement = dataclasses.replace(
                        decision, review_status=STATUS_SUPERSEDED,
                        notes=decision.notes + (
                            "Superseded by a source revision; the recorded "
                            "response is preserved in the history.",))
                    self._store_decision(state, replacement)
        state.setdefault("source_revisions", {})[source_id] = new_sha256
        # Every affected component carries a visible reissue block, even when it
        # had no accepted decision to revert. The block survives recomputation.
        affected_components = {
            clarifications[cid].component for cid in superseded
            if cid in clarifications}
        components = dict(model.components)
        for component_id in affected_components:
            component = components[component_id]
            marker = ModelFact(
                fact_id="source_revision",
                value=new_sha256,
                authority=AUTHORITY_MISSING,
                source_id=source_id,
                source_sha256=new_sha256,
                state="SUPERSEDED",
                detail=("The source revision changed. The question must be "
                        "re-issued from the new revision's evidence before this "
                        "component can progress."))
            facts = tuple(fact for fact in component.facts
                          if fact.fact_id != "source_revision") + (marker,)
            components[component_id] = dataclasses.replace(
                component, facts=facts,
                blockers=unique(component.blockers + (
                    "source revision changed — reissue required",)))
        model = dataclasses.replace(model, components=components)
        state["model"] = recompute(model, self._clarifications(state)).to_dict()
        self._save(state)
        return {
            "source_id": source_id,
            "previous_sha256": current,
            "new_sha256": new_sha256,
            "superseded_clarifications": tuple(superseded),
            "superseded_decisions": tuple(decisions_superseded),
            "reissue_required": bool(superseded),
            "new_draft_created": False,
            "reason": (
                "The evidence pack holds crops for the previous revision. A new "
                "draft is not created from stale crops; the question is marked "
                "for re-issue after the new revision is ingested and rendered."),
        }

    # ------------------------------------------------------------------
    # Safety invariants
    # ------------------------------------------------------------------
    def assert_no_release(self) -> None:
        state = self._load()
        model = self._model(state)
        for component in model.components.values():
            if component.fabrication_ready:
                raise AssertionError(
                    f"{component.component_id} is marked fabrication_ready")
            if component.readiness == READINESS_APPROVED:
                raise AssertionError(
                    f"{component.component_id} is marked approved for release")
            for fact in component.facts:
                if fact.authority == APPROVAL_AUTHORITY and fact.state == "CURRENT":
                    raise AssertionError(
                        f"{component.component_id}.{fact.fact_id} carries formal approval")
