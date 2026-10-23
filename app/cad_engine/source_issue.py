"""MILESTONE 15 — EXPLICIT SOURCE ISSUE IDENTITY AND REGISTER.

WHAT THIS IS
============
A small, pure-data record of one source issue:

    exact document bytes (SHA-256) + drawing number + revision
    + the source's own issue status/date (when evidenced)
    + an EXPLICIT supersession relationship (when evidenced)
    + the citation the values were read from.

A `SourceIssueRegister` holds the issues a caller explicitly knows about and answers only
two questions:

    * is this exact issue one of the registered issues?
    * among the registered issues for this drawing, is there exactly one that is not
      explicitly superseded?

It never selects an issue by filename, revision ordering, date, page count or recency.
Two current issues without an explicit supersession relationship are a CONFLICT and
resolve to UNVERIFIED. A missing revision is an incomplete identity and resolves to
UNVERIFIED. Nothing here invents a document id, hash, revision, issue date or approval.

ISSUE STATUS IS NOT APPROVAL
============================
The issue-status vocabulary is the conservative one already used by
`app.cad_engine.plate_hole_source_evidence`: FOR_APPROVAL, FOR_CONSTRUCTION, APPROVED,
UNKNOWN. Only APPROVED is an approved instruction. FOR_CONSTRUCTION is not APPROVED, and
no revision number or date is treated as proof of either applicability or approval.
"""
from __future__ import annotations

import dataclasses
import datetime
import re
from typing import Any

from app.cad_engine.plate_hole_source_evidence import (
    ISSUE_APPROVED,
    ISSUE_FOR_APPROVAL,
    ISSUE_FOR_CONSTRUCTION,
    ISSUE_STATUSES,
    ISSUE_UNKNOWN,
)

__all__ = [
    "ISSUE_FOR_APPROVAL", "ISSUE_FOR_CONSTRUCTION", "ISSUE_APPROVED", "ISSUE_UNKNOWN",
    "ISSUE_STATUSES",
    "SOURCE_ISSUE_CURRENT", "SOURCE_ISSUE_SUPERSEDED", "SOURCE_ISSUE_UNVERIFIED",
    "SOURCE_ISSUE_STATUSES",
    "SourceIssueRef", "SourceIssueIdentity", "SourceIssueResolution", "SourceIssueRegister",
    "is_approved_issue",
]

SOURCE_ISSUE_CURRENT = "CURRENT"
SOURCE_ISSUE_SUPERSEDED = "SUPERSEDED"
SOURCE_ISSUE_UNVERIFIED = "UNVERIFIED"
SOURCE_ISSUE_STATUSES = (
    SOURCE_ISSUE_CURRENT, SOURCE_ISSUE_SUPERSEDED, SOURCE_ISSUE_UNVERIFIED,
)

_SHA256 = re.compile(r"^[0-9a-f]{64}$")


def _text(value: Any, name: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{name} must be a non-empty string.")
    return value.strip()


def _sha(value: Any, name: str) -> str:
    value = _text(value, name).lower()
    if not _SHA256.fullmatch(value):
        raise ValueError(f"{name} must be a 64-character lowercase SHA-256 digest.")
    return value


def _optional_text(value: Any, name: str) -> str | None:
    if value is None:
        return None
    return _text(value, name)


@dataclasses.dataclass(frozen=True)
class SourceIssueRef:
    """The exact predecessor identity in an explicit supersession relationship."""
    document_sha256: str
    drawing_number: str
    revision: str | None = None

    def __post_init__(self) -> None:
        object.__setattr__(
            self, "document_sha256", _sha(self.document_sha256, "document_sha256"))
        object.__setattr__(
            self, "drawing_number", _text(self.drawing_number, "drawing_number"))
        object.__setattr__(self, "revision", _optional_text(self.revision, "revision"))

    @property
    def key(self) -> tuple[str, str, str | None]:
        return (self.document_sha256, self.drawing_number,
                None if self.revision is None else self.revision.strip())


@dataclasses.dataclass(frozen=True)
class SourceIssueIdentity:
    """One exact source issue, as far as the caller has evidenced it.

    `revision` may be None when the source does not state one; that is an INCOMPLETE
    identity, never a licence to use a default. `supersedes` is populated only when an
    explicit relationship was established; the register never infers one.
    """
    document_sha256: str
    drawing_number: str
    revision: str | None = None
    issue_status: str = ISSUE_UNKNOWN
    issue_date: datetime.date | None = None
    document_id: str | None = None
    project_id: str | None = None
    supersedes: SourceIssueRef | None = None
    citation: str = ""

    def __post_init__(self) -> None:
        object.__setattr__(
            self, "document_sha256", _sha(self.document_sha256, "document_sha256"))
        object.__setattr__(
            self, "drawing_number", _text(self.drawing_number, "drawing_number"))
        object.__setattr__(self, "revision", _optional_text(self.revision, "revision"))
        if self.issue_status not in ISSUE_STATUSES:
            raise ValueError(
                f"issue_status must be one of {list(ISSUE_STATUSES)} "
                f"(got {self.issue_status!r}).")
        if self.issue_date is not None and not isinstance(
                self.issue_date, datetime.date):
            raise ValueError("issue_date must be a datetime.date or None.")
        object.__setattr__(
            self, "document_id", _optional_text(self.document_id, "document_id"))
        object.__setattr__(
            self, "project_id", _optional_text(self.project_id, "project_id"))
        if self.supersedes is not None and not isinstance(
                self.supersedes, SourceIssueRef):
            raise TypeError("supersedes must be a SourceIssueRef or None.")
        object.__setattr__(self, "citation", _text(self.citation, "citation"))
        if self.supersedes is not None and self.supersedes.key == self.key:
            raise ValueError("an issue cannot supersede itself.")

    @property
    def key(self) -> tuple[str, str, str | None]:
        return (self.document_sha256, self.drawing_number, self.revision)

    @property
    def identity_complete(self) -> bool:
        """True exactly when the exact document/drawing/revision identity is stated."""
        return self.revision is not None

    @property
    def is_approved(self) -> bool:
        """Only APPROVED is an approved instruction; FOR_CONSTRUCTION is not."""
        return self.issue_status == ISSUE_APPROVED


@dataclasses.dataclass(frozen=True)
class SourceIssueResolution:
    """What the register can state about one drawing, without choosing an issue."""
    status: str
    issue: SourceIssueIdentity | None
    alternatives: tuple[SourceIssueIdentity, ...] = ()
    detail: str = ""

    @property
    def resolved(self) -> bool:
        return self.status == SOURCE_ISSUE_CURRENT and self.issue is not None


@dataclasses.dataclass(frozen=True)
class SourceIssueRegister:
    """An explicit set of known source issues. No discovery, no ranking, no inference."""
    issues: tuple[SourceIssueIdentity, ...]

    def __post_init__(self) -> None:
        if not isinstance(self.issues, tuple):
            raise TypeError("issues must be a tuple.")
        if not all(isinstance(issue, SourceIssueIdentity) for issue in self.issues):
            raise TypeError("issues must contain SourceIssueIdentity values.")
        keys = [issue.key for issue in self.issues]
        if len(set(keys)) != len(keys):
            raise ValueError("the register records the same issue identity more than once.")

    def exact(
        self, document_sha256: str, drawing_number: str, revision: str | None,
    ) -> SourceIssueIdentity | None:
        key = (document_sha256.lower(), drawing_number, revision)
        return next((issue for issue in self.issues if issue.key == key), None)

    def resolve_for(self, issue: SourceIssueIdentity) -> SourceIssueResolution:
        if not isinstance(issue, SourceIssueIdentity):
            raise TypeError("issue must be a SourceIssueIdentity.")
        return self.resolve(issue.drawing_number, issue.document_sha256, issue.revision)

    def resolve(
        self, drawing_number: str, document_sha256: str, revision: str | None,
    ) -> SourceIssueResolution:
        registered = self.exact(document_sha256, drawing_number, revision)
        if registered is None:
            return SourceIssueResolution(
                SOURCE_ISSUE_UNVERIFIED, None,
                detail=f"issue {drawing_number!r} revision {revision!r} is not registered.")
        if not registered.identity_complete:
            return SourceIssueResolution(
                SOURCE_ISSUE_UNVERIFIED, registered,
                detail="the source issue states no revision; its identity is incomplete.")
        if self._superseded_by(registered) is not None:
            return SourceIssueResolution(
                SOURCE_ISSUE_SUPERSEDED, registered,
                alternatives=tuple(self.issues_for(drawing_number)),
                detail="an explicit supersession relationship names this issue as the "
                       "predecessor.")

        current = self._current_issues(drawing_number)
        if len(current) == 1 and current[0].key == registered.key:
            return SourceIssueResolution(
                SOURCE_ISSUE_CURRENT, registered,
                alternatives=tuple(self.issues_for(drawing_number)),
                detail="exactly one registered issue for this drawing is not explicitly "
                       "superseded.")
        if len(current) > 1:
            return SourceIssueResolution(
                SOURCE_ISSUE_UNVERIFIED, None,
                alternatives=current,
                detail=f"{len(current)} registered issues for drawing {drawing_number!r} "
                       "are not explicitly superseded; no issue is chosen by revision "
                       "number or date.")
        return SourceIssueResolution(
            SOURCE_ISSUE_UNVERIFIED, None,
            alternatives=tuple(self.issues_for(drawing_number)),
            detail="no single registered issue for this drawing is current.")

    def issues_for(self, drawing_number: str) -> tuple[SourceIssueIdentity, ...]:
        return tuple(issue for issue in self.issues
                     if issue.drawing_number == drawing_number)

    def conflicts_for(self, drawing_number: str) -> tuple[SourceIssueIdentity, ...]:
        """The current issues when there is more than one; otherwise empty."""
        current = self._current_issues(drawing_number)
        return current if len(current) > 1 else ()

    def _superseded_by(self, issue: SourceIssueIdentity) -> SourceIssueIdentity | None:
        for candidate in self.issues:
            if candidate.supersedes is not None and candidate.supersedes.key == issue.key:
                return candidate
        return None

    def _current_issues(self, drawing_number: str) -> tuple[SourceIssueIdentity, ...]:
        issues = tuple(issue for issue in self.issues_for(drawing_number)
                       if issue.identity_complete)
        return tuple(issue for issue in issues if self._superseded_by(issue) is None)


def is_approved_issue(issue: SourceIssueIdentity) -> bool:
    """Only APPROVED is an approved instruction. FOR_CONSTRUCTION is not APPROVED."""
    return issue.is_approved
