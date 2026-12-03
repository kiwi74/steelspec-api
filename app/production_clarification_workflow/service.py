"""M1.0 — internal clarification service.

Enforces the architecture's role, authority, lifecycle, token, evidence and audit rules.
It has no FastAPI route, no frontend and no public exposure. The service is constructed with
``enabled=True`` only by tests; the production factory follows the feature flag, which is OFF by
default.

M1.1.1 WORKSPACE COMPATIBILITY
==============================
The service's actor model is ROLE-BASED, not owner-id-based. A project-owner or fabricator
action is admitted for any authenticated workspace member who presents the ``PROJECT_OWNER``
or ``FABRICATOR`` role; the actor identity is recorded in the audit event, never compared to
``projects.user_id``. A workspace member therefore cannot answer an engineering question by
presenting a fabricator role, because the engineering paths are separately role-gated and
``record_owner_fabricator_response`` refuses a clarification whose intended role is not the
fabricator. External share-link responses remain unverified, scoped to one clarification and
one role, and carry no workspace identity at all.
"""
from __future__ import annotations

import datetime as _datetime
import hashlib
import hmac
import secrets
import uuid
from collections.abc import Sequence
from typing import Any

from app.production_clarification_workflow.domain import (
    ACTOR_NOT_PERMITTED,
    APPROVAL_NOT_PERMITTED,
    AUTHORITY_EXTERNAL_RESPONDENT_UNVERIFIED,
    CATEGORIES,
    CLARIFICATION_CLOSED,
    CLARIFICATION_NOT_DRAFT,
    CLARIFICATION_NOT_FOUND,
    CLARIFICATION_WORKFLOW_DISABLED,
    EVIDENCE_DRAWING_NOT_FOUND,
    EVIDENCE_IMMUTABLE_AFTER_SEND,
    INVALID_CATEGORY,
    INVALID_ROLE,
    MISSING_REQUIRED_FIELD,
    OWNER_CANNOT_ANSWER_ENGINEERING,
    RECEIPT_NOT_AVAILABLE,
    RECIPIENT_EMAIL_REQUIRED,
    RECIPIENT_NAME_REQUIRED,
    RESPONDENT_NAME_REQUIRED,
    RESPONSE_TEXT_REQUIRED,
    REVIEW_NOT_AVAILABLE,
    REVIEW_OUTCOMES,
    REVIEW_OUTCOME_INVALID,
    ROLE_NOT_PERMITTED,
    SHARE_LINK_EXPIRED,
    SHARE_LINK_REVOKED,
    SHARE_LINK_ROLE_MISMATCH,
    SHARE_LINK_UNKNOWN,
    SHARE_LINK_USED,
    STATUS_FABRICATOR_REVIEWED,
    STATUS_TRANSITION_REFUSED,
    ClarificationEvent,
    ClarificationEvidence,
    ClarificationRecord,
    ClarificationResponse,
    ClarificationReview,
    ClarificationWorkflowRefused,
    IssuedShareLink,
    ShareLink,
    validate_options,
    validate_region,
    validate_sha256,
)
from app.production_clarification_workflow.evidence import (
    EvidenceAuthority,
    LiveEvidenceAuthority,
    require_evidence_authority,
)
from app.production_clarification_workflow.feature_flag import workflow_enabled
from app.production_clarification_workflow.repository import ClarificationRepository
from app.visual_clarification.domain import (
    APPROVAL_NOT_AN_APPROVAL,
    AUTHORITY_ENGINEER_APPROVAL,
    AUTHORITY_ENGINEER_CONFIRMATION,
    AUTHORITY_FABRICATOR_INTERPRETATION,
    FABRICATION_AUTHORITY_NONE,
    IDENTITY_LOCAL_OWNER,
    IDENTITY_UNVERIFIED_LINK,
    REFERRAL_RESPONSE_KINDS,
    RESPONSE_KINDS,
    ROLE_DESIGNER,
    ROLE_ENGINEER,
    ROLE_FABRICATOR,
    ROLE_PROJECT_OWNER,
    ROLES,
    STATUS_CLOSED,
    STATUS_DRAFT,
    STATUS_READY_TO_SEND,
    STATUS_RESPONSE_RECEIVED,
    STATUS_REVIEW_REQUIRED,
    STATUS_ROUTED_TO_ENGINEER,
    STATUS_SENT,
    STATUS_VIEWED,
    DecisionRecord,
    ResponseOption,
)

DEFAULT_LINK_TTL_DAYS = 14
_OWNER_ROLES = (ROLE_PROJECT_OWNER, ROLE_FABRICATOR)


def _system_now() -> _datetime.datetime:
    return _datetime.datetime.now(_datetime.timezone.utc)


def _iso(moment: _datetime.datetime) -> str:
    return moment.astimezone(_datetime.timezone.utc).isoformat()


def _parse(value: str) -> _datetime.datetime:
    moment = _datetime.datetime.fromisoformat(value.replace("Z", "+00:00"))
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=_datetime.timezone.utc)
    return moment


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def _text(value: Any, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ClarificationWorkflowRefused(
            MISSING_REQUIRED_FIELD, f"{field} must be a non-empty string.")
    return value.strip()


class ClarificationWorkflowService:
    """Internal service. No route or UI is registered anywhere in M1.0."""

    def __init__(
        self,
        repository: ClarificationRepository,
        *,
        enabled: bool = False,
        clock=None,
        token_factory=None,
        link_ttl_days: int = DEFAULT_LINK_TTL_DAYS,
        evidence_authority: EvidenceAuthority | None = None,
    ) -> None:
        if link_ttl_days < 1:
            raise ValueError("link_ttl_days must be positive")
        self.repository = repository
        self.enabled = bool(enabled)
        self.evidence_authority = evidence_authority
        self._clock = clock or _system_now
        self._token_factory = token_factory or (lambda: secrets.token_urlsafe(32))
        self._link_ttl = _datetime.timedelta(days=link_ttl_days)

    # ------------------------------------------------------------------
    # Guards and helpers
    # ------------------------------------------------------------------
    def _require_enabled(self) -> None:
        if not self.enabled:
            raise ClarificationWorkflowRefused(
                CLARIFICATION_WORKFLOW_DISABLED,
                "the M1 clarification workflow foundation is disabled by its feature flag.")

    def _workspace_actor(self, actor_role: str, actor_identity: str) -> None:
        # M1.1.1 — a ROLE check, not an owner-id check. Any authenticated workspace
        # member may act in the project-owner/fabricator role; the identity is recorded
        # in the audit event and is never compared to `projects.user_id`.
        if actor_role not in _OWNER_ROLES:
            raise ClarificationWorkflowRefused(
                ACTOR_NOT_PERMITTED,
                "only a workspace actor holding the project-owner or fabricator role may "
                "act here.")
        _text(actor_identity, "actor_identity")

    def _get(self, clarification_id: str) -> ClarificationRecord:
        record = self.repository.get_clarification(clarification_id)
        if record is None:
            raise ClarificationWorkflowRefused(
                CLARIFICATION_NOT_FOUND, f"no clarification {clarification_id!r}.")
        return record

    def _make_event(
        self, clarification_id: str, *, status: str, actor_role: str,
        actor_identity: str, note: str,
    ) -> ClarificationEvent:
        return ClarificationEvent(
            event_id=str(uuid.uuid4()),
            clarification_id=clarification_id,
            at=_iso(self._clock()),
            status=status,
            actor_role=actor_role,
            actor_identity=actor_identity,
            note=note,
        )

    def _event(
        self, clarification_id: str, *, status: str, actor_role: str,
        actor_identity: str, note: str,
    ) -> ClarificationEvent:
        return self.repository.append_event(self._make_event(
            clarification_id, status=status, actor_role=actor_role,
            actor_identity=actor_identity, note=note))

    def _update(
        self, record: ClarificationRecord, *, status: str,
        current_decision_id: str | None = None,
        current_review_id: str | None = None,
        conflict_status: str | None = None,
        closed_at: str | None = None,
    ) -> ClarificationRecord:
        return self.repository.update_clarification(
            record.clarification_id,
            expected_version=record.version,
            status=status,
            updated_at=_iso(self._clock()),
            current_decision_id=(
                record.current_decision_id if current_decision_id is None
                else current_decision_id),
            current_review_id=(
                record.current_review_id if current_review_id is None
                else current_review_id),
            closed_at=record.closed_at if closed_at is None else closed_at,
            conflict_status=(
                record.conflict_status if conflict_status is None else conflict_status),
        )

    # ------------------------------------------------------------------
    # Creation and evidence
    # ------------------------------------------------------------------
    def create_clarification(
        self,
        *,
        project_id: str,
        subject_key: str,
        category: str,
        component: str,
        title: str,
        question: str,
        why: str,
        interpretation: str,
        information_needed: str,
        downstream_impact: str,
        intended_role: str,
        allowed_roles: Sequence[str],
        options: Sequence[ResponseOption],
        source_id: str,
        source_sha256: str | None,
        revision: str,
        created_by: str,
    ) -> ClarificationRecord:
        self._require_enabled()
        _text(project_id, "project_id")
        _text(subject_key, "subject_key")
        _text(component, "component")
        _text(title, "title")
        _text(question, "question")
        _text(why, "why")
        _text(created_by, "created_by")
        if category not in CATEGORIES:
            raise ClarificationWorkflowRefused(
                INVALID_CATEGORY, f"unknown clarification category {category!r}.")
        if intended_role not in ROLES:
            raise ClarificationWorkflowRefused(
                INVALID_ROLE, f"unknown intended role {intended_role!r}.")
        allowed = tuple(allowed_roles)
        if not allowed or any(role not in ROLES for role in allowed):
            raise ClarificationWorkflowRefused(
                INVALID_ROLE, "allowed_roles must be a non-empty subset of the known roles.")
        if intended_role not in allowed:
            raise ClarificationWorkflowRefused(
                INVALID_ROLE, "allowed_roles must include the intended role.")
        validated_options = validate_options(options)
        source_sha = validate_sha256(source_sha256, "source_sha256", required=False)
        now = _iso(self._clock())
        record = ClarificationRecord(
            clarification_id=str(uuid.uuid4()),
            project_id=project_id,
            subject_key=subject_key,
            category=category,
            component=component,
            title=title,
            question=question,
            why=why,
            interpretation=interpretation,
            information_needed=information_needed,
            downstream_impact=downstream_impact,
            intended_role=intended_role,
            allowed_roles=allowed,
            options=validated_options,
            status=STATUS_DRAFT,
            version=1,
            source_id=source_id,
            source_sha256=source_sha,
            revision=revision,
            created_by=created_by,
            created_at=now,
            updated_at=now,
        )
        created = self.repository.create_clarification(record)
        self._event(
            created.clarification_id, status=STATUS_DRAFT, actor_role=ROLE_PROJECT_OWNER,
            actor_identity=created_by,
            note="Draft clarification created; no response and no approval recorded.",
        )
        return created

    def bind_evidence(
        self,
        clarification_id: str,
        *,
        actor_role: str,
        actor_identity: str,
        evidence_id: str | None = None,
        caption: str,
        role: str,
        document_id: str,
        source_sha256: str,
        drawing_id: str | None,
        drawing_number: str,
        page_number: int,
        revision: str,
        view_reference: str | None,
        region: Sequence[float] | None,
        crop_sha256: str,
        provenance: str,
        scope_limitation: str | None,
    ) -> ClarificationEvidence:
        self._require_enabled()
        self._workspace_actor(actor_role, actor_identity)
        record = self._get(clarification_id)
        if record.status != STATUS_DRAFT:
            raise ClarificationWorkflowRefused(
                EVIDENCE_IMMUTABLE_AFTER_SEND,
                "evidence is immutable once the clarification has been sent.")
        _text(document_id, "document_id")
        _text(caption, "caption")
        _text(role, "role")
        _text(drawing_number, "drawing_number")
        _text(revision, "revision")
        _text(provenance, "provenance")
        if not isinstance(page_number, int) or isinstance(page_number, bool) or page_number < 1:
            raise ClarificationWorkflowRefused(
                MISSING_REQUIRED_FIELD, "page_number must be a positive integer.")
        source_sha = validate_sha256(source_sha256, "source_sha256", required=True)
        crop_sha = validate_sha256(crop_sha256, "crop_sha256", required=True)
        normalised_region = validate_region(region)
        if not isinstance(drawing_id, str) or not drawing_id.strip():
            raise ClarificationWorkflowRefused(
                EVIDENCE_DRAWING_NOT_FOUND,
                "verified evidence requires the source drawing and its identity.")
        require_evidence_authority(self.evidence_authority).verify(
            project_id=record.project_id,
            document_id=document_id,
            source_sha256=str(source_sha),
            drawing_id=drawing_id,
            drawing_number=drawing_number,
            page_number=page_number,
            revision=revision,
            region=normalised_region,
            crop_sha256=str(crop_sha),
        )
        evidence = ClarificationEvidence(
            evidence_id=evidence_id or str(uuid.uuid4()),
            clarification_id=clarification_id,
            caption=caption,
            role=role,
            document_id=document_id,
            source_sha256=str(source_sha),
            drawing_id=drawing_id,
            drawing_number=drawing_number,
            page_number=page_number,
            revision=revision,
            view_reference=view_reference,
            region=normalised_region,
            crop_sha256=str(crop_sha),
            provenance=provenance,
            scope_limitation=scope_limitation,
            created_at=_iso(self._clock()),
        )
        stored = self.repository.add_evidence(evidence)
        self._event(
            clarification_id, status=record.status, actor_role=actor_role,
            actor_identity=actor_identity,
            note=f"Evidence {stored.evidence_id!r} bound to the source document.",
        )
        return stored

    # ------------------------------------------------------------------
    # Share links
    # ------------------------------------------------------------------
    def send_clarification(
        self,
        clarification_id: str,
        *,
        actor_role: str,
        actor_identity: str,
        recipient_name: str,
        recipient_email: str,
        role: str,
    ) -> IssuedShareLink:
        self._require_enabled()
        self._workspace_actor(actor_role, actor_identity)
        record = self._get(clarification_id)
        if record.status not in (
            STATUS_DRAFT, STATUS_READY_TO_SEND, STATUS_ROUTED_TO_ENGINEER,
        ):
            raise ClarificationWorkflowRefused(
                CLARIFICATION_NOT_DRAFT, "only an open clarification may be sent.")
        if not isinstance(recipient_name, str) or not recipient_name.strip():
            raise ClarificationWorkflowRefused(
                RECIPIENT_NAME_REQUIRED, "the fabricator must supply the recipient name.")
        if not isinstance(recipient_email, str) or not recipient_email.strip():
            raise ClarificationWorkflowRefused(
                RECIPIENT_EMAIL_REQUIRED, "the fabricator must supply the recipient email.")
        if role not in (ROLE_FABRICATOR, ROLE_ENGINEER, ROLE_DESIGNER):
            raise ClarificationWorkflowRefused(
                ROLE_NOT_PERMITTED,
                "an external link is scoped to fabricator, engineer or designer; "
                "the project-owner role is not an external link role.")
        if role not in record.allowed_roles:
            raise ClarificationWorkflowRefused(
                ROLE_NOT_PERMITTED, f"role {role!r} is not allowed for this clarification.")
        token = str(self._token_factory())
        now = self._clock()
        link = ShareLink(
            token_id=str(uuid.uuid4()),
            clarification_id=clarification_id,
            project_id=record.project_id,
            role=role,
            token_hash=hash_token(token),
            recipient_name=recipient_name.strip(),
            recipient_email=recipient_email.strip(),
            identity_status=IDENTITY_UNVERIFIED_LINK,
            created_by=actor_identity,
            created_at=_iso(now),
            expires_at=_iso(now + self._link_ttl),
        )
        event = self._make_event(
            clarification_id, status=STATUS_SENT, actor_role=actor_role,
            actor_identity=actor_identity,
            note=f"Scoped link issued to {link.recipient_name!r} for role {role}.",
        )
        stored = self.repository.send_clarification_atomic(
            link=link, event=event, updated_at=_iso(now))
        return IssuedShareLink(token=token, link=stored)

    def revoke_share_link(
        self, token_id: str, *, actor_role: str, actor_identity: str,
    ) -> ShareLink:
        self._require_enabled()
        self._workspace_actor(actor_role, actor_identity)
        link = self.repository.get_share_link(token_id)
        if link is None:
            raise ClarificationWorkflowRefused(
                SHARE_LINK_UNKNOWN, f"no share link {token_id!r}.")
        record = self._get(link.clarification_id)
        event = self._make_event(
            link.clarification_id, status=record.status, actor_role=actor_role,
            actor_identity=actor_identity,
            note=f"Share link {token_id!r} revoked.",
        )
        return self.repository.revoke_share_link_atomic(
            token_id=token_id, revoked_at=_iso(self._clock()), event=event)

    def _resolve_link(self, token: str) -> ShareLink:
        token_hash = hash_token(token)
        link = self.repository.get_share_link_by_hash(token_hash)
        if link is None or not hmac.compare_digest(link.token_hash, token_hash):
            raise ClarificationWorkflowRefused(
                SHARE_LINK_UNKNOWN, "the share link is not recognised.")
        if link.revoked_at is not None:
            raise ClarificationWorkflowRefused(
                SHARE_LINK_REVOKED, "the share link was revoked.")
        if link.used_at is not None:
            raise ClarificationWorkflowRefused(
                SHARE_LINK_USED, "the share link already has its one submission.")
        if _parse(link.expires_at) <= self._clock().astimezone(_datetime.timezone.utc):
            raise ClarificationWorkflowRefused(
                SHARE_LINK_EXPIRED, "the share link has expired.")
        return link

    def open_link(self, token: str) -> tuple[ShareLink, ClarificationRecord]:
        """What a link holder may see: the link and its clarification, without recording anything.

        Unknown, revoked and expired links are refused exactly as for an answer. A link that has
        already had its one submission is returned (``used_at`` is set) so the page can say so
        instead of offering a second answer. Opening a link changes nothing.
        """
        self._require_enabled()
        token_hash = hash_token(token)
        link = self.repository.get_share_link_by_hash(token_hash)
        if link is None or not hmac.compare_digest(link.token_hash, token_hash):
            raise ClarificationWorkflowRefused(
                SHARE_LINK_UNKNOWN, "the share link is not recognised.")
        if link.revoked_at is not None:
            raise ClarificationWorkflowRefused(
                SHARE_LINK_REVOKED, "the share link was revoked.")
        if link.used_at is None and _parse(link.expires_at) <= self._clock().astimezone(
                _datetime.timezone.utc):
            raise ClarificationWorkflowRefused(
                SHARE_LINK_EXPIRED, "the share link has expired.")
        return link, self._get(link.clarification_id)

    # ------------------------------------------------------------------
    # Receipt
    # ------------------------------------------------------------------
    def get_receipt(self, token: str) -> ClarificationResponse:
        """View the recorded submission without allowing a second one."""
        self._require_enabled()
        token_hash = hash_token(token)
        link = self.repository.get_share_link_by_hash(token_hash)
        if link is None or not hmac.compare_digest(link.token_hash, token_hash):
            raise ClarificationWorkflowRefused(
                SHARE_LINK_UNKNOWN, "the share link is not recognised.")
        if not link.response_decision_id:
            raise ClarificationWorkflowRefused(
                RECEIPT_NOT_AVAILABLE, "no submission has been recorded for this link.")
        decision = self.repository.get_decision(link.response_decision_id)
        if decision is None:
            raise ClarificationWorkflowRefused(
                RECEIPT_NOT_AVAILABLE, "the recorded decision is not available.")
        return ClarificationResponse(
            decision=decision,
            clarification=self._get(link.clarification_id),
            share_link=link,
        )

    # ------------------------------------------------------------------
    # Responses
    # ------------------------------------------------------------------
    def record_external_response(
        self,
        token: str,
        *,
        respondent_name: str,
        option_id: str,
        free_text: str = "",
    ) -> ClarificationResponse:
        """One unverified external response. No role/authority argument exists by design."""
        self._require_enabled()
        if not isinstance(respondent_name, str) or not respondent_name.strip():
            raise ClarificationWorkflowRefused(
                RESPONDENT_NAME_REQUIRED,
                "the external respondent must supply a name; it is recorded as supplied, "
                "not verified.")
        link = self._resolve_link(token)
        record = self._get(link.clarification_id)
        if record.status not in (STATUS_SENT, STATUS_VIEWED, STATUS_ROUTED_TO_ENGINEER):
            raise ClarificationWorkflowRefused(
                CLARIFICATION_CLOSED,
                f"clarification is {record.status}; it is not open for a response.")
        if link.role not in record.allowed_roles:
            raise ClarificationWorkflowRefused(
                SHARE_LINK_ROLE_MISMATCH,
                "the link's role scope is not permitted to answer this clarification.")
        option = record.option(option_id)
        if option.authority_state == AUTHORITY_ENGINEER_APPROVAL:
            raise ClarificationWorkflowRefused(
                APPROVAL_NOT_PERMITTED,
                "no clarification response may record formal engineering approval.")
        if option.requires_free_text and not free_text.strip():
            raise ClarificationWorkflowRefused(
                RESPONSE_TEXT_REQUIRED, "this option requires a written response.")

        evidence = self.repository.list_evidence(record.clarification_id)
        conflict = bool(option.conflicts_with_evidence)
        referral = bool(
            option.response_kind in REFERRAL_RESPONSE_KINDS
            or option.requires_engineer_referral
            or option.is_not_sure)
        if conflict:
            new_status = STATUS_REVIEW_REQUIRED
            conflict_status = "PRINTED_EVIDENCE_DISAGREES"
        elif referral:
            new_status = STATUS_ROUTED_TO_ENGINEER
            conflict_status = "NONE"
        else:
            new_status = STATUS_RESPONSE_RECEIVED
            conflict_status = "NONE"
        notes = [
            "Unverified external respondent; this is not verified engineer confirmation "
            "and not formal engineering approval.",
        ]
        if conflict:
            notes.append(
                "The recorded response conflicts with printed evidence; both are preserved "
                "and the response is not applied.")
        if referral:
            notes.append(
                "Referral recorded; the same question may be routed to the engineer.")
        decision_id = str(uuid.uuid4())
        decision = DecisionRecord(
            decision_id=decision_id,
            clarification_id=record.clarification_id,
            project_id=record.project_id,
            subject_key=record.subject_key,
            component=record.component,
            chosen_option_id=option.option_id,
            chosen_option_label=option.label,
            response_kind=option.response_kind,
            free_text=free_text.strip(),
            respondent_role=link.role,
            respondent_identity=respondent_name.strip(),
            identity_status=IDENTITY_UNVERIFIED_LINK,
            decision_time=_iso(self._clock()),
            source_id=record.source_id,
            source_document=(
                evidence[0].drawing_number if evidence else record.source_id),
            source_sha256=(
                record.source_sha256
                or (evidence[0].source_sha256 if evidence else "")),
            revision=record.revision or (evidence[0].revision if evidence else ""),
            evidence_snapshot=tuple(item.snapshot() for item in evidence),
            question=record.question,
            options_offered=tuple(item.option_id for item in record.options),
            authority_state=AUTHORITY_EXTERNAL_RESPONDENT_UNVERIFIED,
            review_status=new_status,
            approval_status=APPROVAL_NOT_AN_APPROVAL,
            fabrication_authority=FABRICATION_AUTHORITY_NONE,
            model_before={},
            model_after={},
            downstream_components_affected=(),
            invalidated_checks=(),
            conflict_status=conflict_status,
            notes=tuple(notes),
        )
        event = self._make_event(
            record.clarification_id, status=new_status, actor_role=link.role,
            actor_identity=respondent_name.strip(),
            note=(
                "Unverified external response recorded; not engineer confirmation "
                "and not formal approval."),
        )
        stored = self.repository.record_response_atomic(
            decision=decision,
            link_id=link.token_id,
            used_at=_iso(self._clock()),
            new_status=new_status,
            conflict_status=conflict_status,
            event=event,
        )
        updated = self._get(record.clarification_id)
        attached_link = self.repository.get_share_link(link.token_id) or link
        return ClarificationResponse(
            decision=stored, clarification=updated, share_link=attached_link)

    def record_owner_fabricator_response(
        self,
        clarification_id: str,
        *,
        actor_role: str,
        actor_identity: str,
        option_id: str,
        free_text: str = "",
    ) -> ClarificationResponse:
        self._require_enabled()
        self._workspace_actor(actor_role, actor_identity)
        record = self._get(clarification_id)
        if record.intended_role != ROLE_FABRICATOR:
            raise ClarificationWorkflowRefused(
                OWNER_CANNOT_ANSWER_ENGINEERING,
                "the project owner/fabricator cannot answer an engineering or designer "
                "clarification, even if they issued the link.")
        if record.status not in (STATUS_SENT, STATUS_VIEWED):
            raise ClarificationWorkflowRefused(
                CLARIFICATION_NOT_DRAFT,
                "the clarification is not open for an owner/fabricator response.")
        option = record.option(option_id)
        if option.authority_state == AUTHORITY_ENGINEER_APPROVAL:
            raise ClarificationWorkflowRefused(
                APPROVAL_NOT_PERMITTED,
                "no clarification response may record formal engineering approval.")
        if option.authority_state == AUTHORITY_ENGINEER_CONFIRMATION:
            raise ClarificationWorkflowRefused(
                ROLE_NOT_PERMITTED,
                "a fabricator response cannot carry engineer-confirmation authority.")
        if option.requires_free_text and not free_text.strip():
            raise ClarificationWorkflowRefused(
                RESPONSE_TEXT_REQUIRED, "this option requires a written response.")
        conflict = bool(option.conflicts_with_evidence)
        new_status = STATUS_REVIEW_REQUIRED if conflict else STATUS_RESPONSE_RECEIVED
        conflict_status = "PRINTED_EVIDENCE_DISAGREES" if conflict else "NONE"
        notes = [
            "Project owner acting as fabricator. Fabricator interpretation only; "
            "not engineer confirmation and not formal approval.",
        ]
        if conflict:
            notes.append(
                "The recorded response conflicts with printed evidence; both are preserved "
                "and the response is not applied.")
        evidence = self.repository.list_evidence(record.clarification_id)
        decision = DecisionRecord(
            decision_id=str(uuid.uuid4()),
            clarification_id=record.clarification_id,
            project_id=record.project_id,
            subject_key=record.subject_key,
            component=record.component,
            chosen_option_id=option.option_id,
            chosen_option_label=option.label,
            response_kind=option.response_kind,
            free_text=free_text.strip(),
            respondent_role=ROLE_FABRICATOR,
            respondent_identity=actor_identity,
            identity_status=IDENTITY_LOCAL_OWNER,
            decision_time=_iso(self._clock()),
            source_id=record.source_id,
            source_document=(evidence[0].drawing_number if evidence else record.source_id),
            source_sha256=(
                record.source_sha256
                or (evidence[0].source_sha256 if evidence else "")),
            revision=record.revision or (evidence[0].revision if evidence else ""),
            evidence_snapshot=tuple(item.snapshot() for item in evidence),
            question=record.question,
            options_offered=tuple(item.option_id for item in record.options),
            authority_state=AUTHORITY_FABRICATOR_INTERPRETATION,
            review_status=new_status,
            approval_status=APPROVAL_NOT_AN_APPROVAL,
            fabrication_authority=FABRICATION_AUTHORITY_NONE,
            model_before={},
            model_after={},
            downstream_components_affected=(),
            invalidated_checks=(),
            conflict_status=conflict_status,
            notes=tuple(notes),
        )
        event = self._make_event(
            record.clarification_id, status=new_status,
            actor_role=actor_role, actor_identity=actor_identity,
            note="Project owner/fabricator response recorded as a fabricator interpretation.",
        )
        stored = self.repository.record_response_atomic(
            decision=decision,
            link_id=None,
            used_at=_iso(self._clock()),
            new_status=new_status,
            conflict_status=conflict_status,
            event=event,
        )
        return ClarificationResponse(
            decision=stored, clarification=self._get(record.clarification_id))

    def record_fabricator_review(
        self,
        clarification_id: str,
        *,
        actor_role: str,
        actor_identity: str,
        outcome: str,
        note: str = "",
    ) -> ClarificationReview:
        self._require_enabled()
        self._workspace_actor(actor_role, actor_identity)
        record = self._get(clarification_id)
        if outcome not in REVIEW_OUTCOMES:
            raise ClarificationWorkflowRefused(
                REVIEW_OUTCOME_INVALID, f"unknown review outcome {outcome!r}.")
        if record.status not in (STATUS_RESPONSE_RECEIVED, STATUS_REVIEW_REQUIRED):
            raise ClarificationWorkflowRefused(
                REVIEW_NOT_AVAILABLE,
                "a fabricator sufficiency review requires a received external response.")
        if not record.current_decision_id:
            raise ClarificationWorkflowRefused(
                REVIEW_NOT_AVAILABLE, "there is no external response to review.")
        decision = self.repository.get_decision(record.current_decision_id)
        if decision is None or decision.authority_state != AUTHORITY_EXTERNAL_RESPONDENT_UNVERIFIED:
            raise ClarificationWorkflowRefused(
                REVIEW_NOT_AVAILABLE,
                "the current decision is not an unverified external response.")
        review = ClarificationReview(
            review_id=str(uuid.uuid4()),
            clarification_id=clarification_id,
            decision_id=decision.decision_id,
            outcome=outcome,
            note=note.strip(),
            actor_role=actor_role,
            actor_identity=actor_identity,
            reviewed_at=_iso(self._clock()),
        )
        event = self._make_event(
            clarification_id, status=STATUS_FABRICATOR_REVIEWED,
            actor_role=actor_role, actor_identity=actor_identity,
            note=f"Fabricator sufficiency review: {outcome}. Not engineering approval.",
        )
        return self.repository.record_review_atomic(
            review=review, event=event, updated_at=_iso(self._clock()))

    def close_clarification(
        self, clarification_id: str, *, actor_role: str, actor_identity: str,
    ) -> ClarificationRecord:
        self._require_enabled()
        self._workspace_actor(actor_role, actor_identity)
        record = self._get(clarification_id)
        if record.status in (STATUS_CLOSED, "SUPERSEDED"):
            raise ClarificationWorkflowRefused(
                CLARIFICATION_CLOSED, "the clarification is already closed.")
        closed_at = _iso(self._clock())
        event = self._make_event(
            clarification_id, status=STATUS_CLOSED, actor_role=actor_role,
            actor_identity=actor_identity,
            note="Clarification explicitly closed by the project owner/fabricator.",
        )
        return self.repository.close_clarification_atomic(
            clarification_id=clarification_id, closed_at=closed_at, event=event)

    # ------------------------------------------------------------------
    # Audit
    # ------------------------------------------------------------------
    def get_audit(
        self, clarification_id: str, *, actor_role: str, actor_identity: str,
    ) -> dict[str, Any]:
        self._require_enabled()
        self._workspace_actor(actor_role, actor_identity)
        record = self._get(clarification_id)
        return {
            "clarification": record.to_dict(),
            "evidence": [item.to_dict() for item in self.repository.list_evidence(
                clarification_id)],
            "decisions": [item.to_dict() for item in self.repository.list_decisions(
                clarification_id)],
            "events": [item.to_dict() for item in self.repository.list_events(
                clarification_id)],
            "reviews": [item.to_dict() for item in self.repository.list_reviews(
                clarification_id)],
            "share_links": [item.public_dict() for item in self.repository.list_share_links(
                clarification_id)],
            "engineering_approval": False,
            "fabrication_ready": False,
        }

    def list_clarifications(
        self, project_id: str, *, actor_role: str, actor_identity: str,
    ) -> tuple[ClarificationRecord, ...]:
        self._require_enabled()
        self._workspace_actor(actor_role, actor_identity)
        return self.repository.list_clarifications(project_id)


def build_internal_service(
    repository: ClarificationRepository,
) -> ClarificationWorkflowService:
    """Production factory: the flag is OFF unless the operator explicitly enables it."""
    return ClarificationWorkflowService(
        repository, enabled=workflow_enabled(),
        evidence_authority=LiveEvidenceAuthority())
