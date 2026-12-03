"""Engineer links: ask the engineer one question by a link they open with no account.

The workflow (app/production_clarification_workflow) already guarantees the safe parts: the token is
32 random bytes of which only the SHA-256 hash is stored, a link allows ONE submission, expires (14
days), can be revoked, and the answer is recorded as EXTERNAL_RESPONDENT_UNVERIFIED: the name typed is
recorded as typed, never as a verified engineer and never as approval. This module is the thin layer
between that workflow and the HTTP routes in app/main.py:

* what a person creating a link may send (a question and plain options), turned into the
  workflow's own records;
* what a link holder is shown (the question and options only, no project, user or storage detail);
* the refusals, mapped to statuses without saying more than the link holder needs;
* a small rate limit on the two public routes.

Nothing here applies an answer to a drawing or schedule. A verified fabricator, checker or approver must
review the answer before anything uses it, and wherever it is used it is labelled as an unverified
reply by link.
"""
from __future__ import annotations

import re
import threading
import time
from collections import deque
from typing import Any, Mapping, Sequence

from app.production_clarification_workflow.domain import (
    ClarificationRecord,
    ClarificationWorkflowRefused,
    ShareLink,
)
from app.visual_clarification.domain import (
    AUTHORITY_REFERRAL,
    CATEGORY_3,
    RESPONSE_NOT_SURE,
    RESPONSE_SELECT_ALTERNATIVE,
    ResponseOption,
)

OPTION_ID_PATTERN = re.compile(r"^[a-z0-9][a-z0-9-]{0,31}$")
MIN_OPTIONS = 2
MAX_OPTIONS = 8
MAX_LABEL = 400
MAX_TEXT = 4000
NOT_SURE_ID = "not-sure"
NOT_SURE_LABEL = "I am not sure. Please ask me another way, or ask someone else."


class EngineerLinkInputRefused(ValueError):
    """The question a person asked to send was not usable."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


def _clean(value: Any, field: str, *, limit: int, required: bool = True) -> str:
    if not isinstance(value, str):
        if required:
            raise EngineerLinkInputRefused("FIELD_REQUIRED", f"{field} is required.")
        return ""
    text = value.strip()
    if required and not text:
        raise EngineerLinkInputRefused("FIELD_REQUIRED", f"{field} is required.")
    if len(text) > limit:
        raise EngineerLinkInputRefused("FIELD_TOO_LONG", f"{field} is longer than {limit} characters.")
    return text


def build_options(raw: Sequence[Mapping[str, Any]]) -> tuple[ResponseOption, ...]:
    """The engineer's choices, plus one fixed "not sure" choice added by SteelSpec.

    No option may claim authority: every option is stored as a plain alternative with no approval
    and no engineer-confirmation state. The engineer's name and answer are recorded as unverified
    by the workflow whatever the option says.
    """
    if not isinstance(raw, Sequence) or isinstance(raw, (str, bytes)):
        raise EngineerLinkInputRefused("OPTIONS_INVALID", "options must be a list.")
    if not (MIN_OPTIONS <= len(raw) <= MAX_OPTIONS):
        raise EngineerLinkInputRefused(
            "OPTIONS_INVALID", f"give between {MIN_OPTIONS} and {MAX_OPTIONS} options.")
    options: list[ResponseOption] = []
    seen: set[str] = set()
    for item in raw:
        if not isinstance(item, Mapping):
            raise EngineerLinkInputRefused("OPTIONS_INVALID", "each option must be an object.")
        option_id = _clean(item.get("option_id"), "option_id", limit=32)
        if not OPTION_ID_PATTERN.match(option_id) or option_id == NOT_SURE_ID:
            raise EngineerLinkInputRefused(
                "OPTIONS_INVALID", f"option id {option_id!r} is not allowed.")
        if option_id in seen:
            raise EngineerLinkInputRefused("OPTIONS_INVALID", f"option id {option_id!r} is repeated.")
        seen.add(option_id)
        options.append(ResponseOption(
            option_id=option_id,
            label=_clean(item.get("label"), "option label", limit=MAX_LABEL),
            response_kind=RESPONSE_SELECT_ALTERNATIVE,
            description=_clean(item.get("description"), "option description", limit=MAX_LABEL, required=False),
            authority_state=AUTHORITY_REFERRAL,
            requires_free_text=bool(item.get("requires_free_text")),
        ))
    options.append(ResponseOption(
        option_id=NOT_SURE_ID,
        label=NOT_SURE_LABEL,
        response_kind=RESPONSE_NOT_SURE,
        description="",
        authority_state=AUTHORITY_REFERRAL,
        is_not_sure=True,
    ))
    return tuple(options)


def question_fields(body: Mapping[str, Any]) -> dict[str, Any]:
    """The workflow's clarification fields, from what the creator typed."""
    title = _clean(body.get("title"), "title", limit=200)
    question = _clean(body.get("question"), "question", limit=MAX_TEXT)
    why = _clean(body.get("why"), "why", limit=MAX_TEXT)
    return {
        "subject_key": _clean(body.get("subject_key"), "subject_key", limit=120),
        "category": CATEGORY_3,
        "component": _clean(body.get("component") or body.get("subject_key"), "component", limit=120),
        "title": title,
        "question": question,
        "why": why,
        "interpretation": _clean(body.get("interpretation"), "interpretation", limit=MAX_TEXT, required=False),
        "information_needed": _clean(body.get("information_needed"), "information_needed", limit=MAX_TEXT, required=False),
        "downstream_impact": _clean(body.get("downstream_impact"), "downstream_impact", limit=MAX_TEXT, required=False),
        "options": build_options(body.get("options") or []),
        "recipient_name": _clean(body.get("recipient_name"), "recipient_name", limit=200),
        "recipient_email": _clean(body.get("recipient_email"), "recipient_email", limit=320),
    }


def public_view(link: ShareLink, record: ClarificationRecord) -> dict[str, Any]:
    """What the person holding the link sees. Nothing about the project, the people or the storage."""
    answered = link.used_at is not None
    return {
        "title": record.title,
        "question": record.question,
        "why": record.why,
        "information_needed": record.information_needed,
        "recipient_name": link.recipient_name,
        "expires_at": link.expires_at,
        "answered": answered,
        "options": [] if answered else [
            {
                "option_id": o.option_id,
                "label": o.label,
                "description": o.description,
                "requires_free_text": o.requires_free_text,
            }
            for o in record.options
        ],
        "notice": (
            "Your name and answer are recorded exactly as you type them. They are not treated as "
            "verified engineering approval, and nothing changes on a drawing because of your reply "
            "until the fabricator has reviewed it."
        ),
    }


# Refusal code -> (HTTP status, what the link holder is told). Unknown, revoked and expired are
# deliberately told apart only as much as helps the person: they cannot learn anything else.
_PUBLIC_STATUS: dict[str, tuple[int, str]] = {
    "SHARE_LINK_UNKNOWN": (404, "This link is not recognised. Please ask the fabricator for a new one."),
    "SHARE_LINK_REVOKED": (410, "This link has been withdrawn. Please ask the fabricator for a new one."),
    "SHARE_LINK_EXPIRED": (410, "This link has expired. Please ask the fabricator for a new one."),
    "SHARE_LINK_USED": (409, "This link has already been used for its one answer."),
    "RESPONDENT_NAME_REQUIRED": (422, "Please type your name."),
    "OPTION_NOT_FOUND": (422, "Please choose one of the answers offered."),
    "RESPONSE_TEXT_REQUIRED": (422, "This answer needs a written explanation."),
    "CLARIFICATION_CLOSED": (410, "This question has been closed by the fabricator."),
    "CLARIFICATION_WORKFLOW_DISABLED": (503, "Engineer links are not switched on."),
}


def public_refusal(refused: ClarificationWorkflowRefused) -> tuple[int, dict[str, str]]:
    status, message = _PUBLIC_STATUS.get(
        refused.code, (422, "Your answer could not be recorded. Please ask the fabricator."))
    return status, {"refusal": refused.code if refused.code in _PUBLIC_STATUS else "ANSWER_REFUSED", "reason": message}


class RateLimiter:
    """At most ``limit`` calls per ``window`` seconds for one key (a caller's address). In memory."""

    def __init__(self, limit: int = 60, window: float = 60.0, clock=time.monotonic) -> None:
        self.limit = limit
        self.window = window
        self._clock = clock
        self._hits: dict[str, deque[float]] = {}
        self._lock = threading.Lock()

    def allow(self, key: str) -> bool:
        now = self._clock()
        with self._lock:
            hits = self._hits.setdefault(key, deque())
            while hits and now - hits[0] >= self.window:
                hits.popleft()
            if len(hits) >= self.limit:
                return False
            hits.append(now)
            if len(self._hits) > 5000:
                for stale in [k for k, v in self._hits.items() if not v or now - v[-1] >= self.window]:
                    self._hits.pop(stale, None)
            return True
