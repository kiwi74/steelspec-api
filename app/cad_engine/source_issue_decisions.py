"""M57 — EXPLICIT SOURCE-ISSUE APPLICABILITY AND SUPERSESSION DECISIONS.

WHAT THIS IS
============
The typed, append-only decision record for one drawing's source issues, and the pure resolver
that applies a RECORDED decision to the exact issues under evaluation.

Three explicit outcomes:

    GOVERNING_ISSUE   the named issue governs the drawing
    SUPERSEDES        the named governing issue explicitly supersedes another named issue
    UNRESOLVED        the conflict is preserved; no issue is chosen

The decision binds:

    project + drawing number
    the exact source-issue identities under evaluation (SHA-256 + drawing + revision)
    the governing / superseded identity where the kind names one
    reviewer identity and authority basis
    rationale + evidence/citation
    the review/source-set revision it was made against

WHAT IT NEVER DOES
==================
It never chooses an issue by revision number, date, filename or issue label. It never applies
a decision to an issue outside the decision's stated scope. It never treats an UNRESOLVED
decision as a resolution, and a decision record alone never makes package coverage VERIFIED:
the coverage evaluator still requires all completeness and independent engineering limitations
to be satisfied.

AUTHORITY
=========
The current authorization model admits the project owner to the project's review routes. A
decision records `authority_basis = PROJECT_OWNER`, and the reviewer is the authenticated
identity the route supplies. That PROVES project ownership, not qualified engineering or
document-control authority. There is no separate source/document-authority role or credential
in this workload, so the write route refuses to record a real decision until a governance
model explicitly establishes that basis (`SOURCE_ISSUE_AUTHORITY_ESTABLISHED` is False). No
role, credential or reviewer identity is invented here.
"""
from __future__ import annotations

import dataclasses
import datetime
from collections.abc import Mapping, Sequence
from typing import Any

from app.cad_engine.source_issue import (
    SOURCE_ISSUE_CURRENT,
    SOURCE_ISSUE_STATUSES,
    SOURCE_ISSUE_UNVERIFIED,
    SourceIssueIdentity,
    SourceIssueRef,
    SourceIssueRegister,
    SourceIssueResolution,
)

__all__ = [
    "DECISION_GOVERNING_ISSUE",
    "DECISION_SUPERSEDES",
    "DECISION_UNRESOLVED",
    "DECISION_KINDS",
    "AUTHORITY_BASIS_PROJECT_OWNER",
    "AUTHORITY_BASIS_WORKSPACE_APPROVER",
    "AUTHORITY_BASES",
    "SOURCE_ISSUE_AUTHORITY_ESTABLISHED",
    "SOURCE_ISSUE_AUTHORITY_GAP",
    "SOURCE_ISSUE_DECISION_REFUSED_AUTHORITY",
    "SOURCE_ISSUE_DECISION_INVALID",
    "SOURCE_ISSUE_DECISION_MISSING",
    "SOURCE_ISSUE_DECISION_CONTRADICTORY",
    "SOURCE_ISSUE_DECISION_SCOPE",
    "SOURCE_ISSUE_DECISION_STALE",
    "SOURCE_ISSUE_DECISION_PROJECT",
    "SourceIssueDecisionRefused",
    "SourceIssueDecision",
    "SourceIssueDecisionResolution",
    "resolve_with_decisions",
]

DECISION_GOVERNING_ISSUE = "GOVERNING_ISSUE"
DECISION_SUPERSEDES = "SUPERSEDES"
DECISION_UNRESOLVED = "UNRESOLVED"
DECISION_KINDS = (
    DECISION_GOVERNING_ISSUE, DECISION_SUPERSEDES, DECISION_UNRESOLVED,
)

AUTHORITY_BASIS_PROJECT_OWNER = "PROJECT_OWNER"
#: Chad, 2 Dec 2026: the Approver role counts as qualified source/document authority. The basis is
#: never read from a request. It is supplied by the server only when the database has said the
#: authenticated person holds the ``approver`` role in the workspace the project is shared with
#: (``app.workspace_access``), and it is stored with the decision. A project's creator who is NOT an
#: approver still records ``PROJECT_OWNER``, which is still refused below.
AUTHORITY_BASIS_WORKSPACE_APPROVER = "WORKSPACE_APPROVER"
AUTHORITY_BASES = (AUTHORITY_BASIS_PROJECT_OWNER, AUTHORITY_BASIS_WORKSPACE_APPROVER)

#: THE GOVERNANCE PREREQUISITE. The application proves only that the authenticated reviewer
#: is the project's owner (`projects.user_id`). That is authority over the project's records;
#: it is NOT a qualified engineering or document-control authority, and no approved
#: governance model says an owner may decide which source issue governs. There is no separate
#: source/document-authority role or credential to check against, and none is invented here.
#: Real decisions therefore remain BLOCKED at the write route until a governance model
#: explicitly establishes that authority. The resolver remains complete so that decisions
#: recorded under such a model are applied consistently; the integration tests use in-memory
#: decisions only.
SOURCE_ISSUE_AUTHORITY_ESTABLISHED = False
SOURCE_ISSUE_AUTHORITY_GAP = (
    "project ownership proves who may act on this project's records; it does not establish "
    "qualified engineering or document-control authority to decide which source issue "
    "governs. The application cannot distinguish an authorised source/document authority "
    "from an ordinary owner because no such role or credential exists. A governance "
    "decision that explicitly defines and authorises that basis is a prerequisite."
)
SOURCE_ISSUE_DECISION_REFUSED_AUTHORITY = "SOURCE_ISSUE_DECISION_REFUSED_AUTHORITY"

SOURCE_ISSUE_DECISION_INVALID = "SOURCE_ISSUE_DECISION_INVALID"
SOURCE_ISSUE_DECISION_MISSING = "SOURCE_ISSUE_DECISION_MISSING"
SOURCE_ISSUE_DECISION_CONTRADICTORY = "SOURCE_ISSUE_DECISION_CONTRADICTORY"
SOURCE_ISSUE_DECISION_SCOPE = "SOURCE_ISSUE_DECISION_SCOPE"
SOURCE_ISSUE_DECISION_STALE = "SOURCE_ISSUE_DECISION_STALE"
SOURCE_ISSUE_DECISION_PROJECT = "SOURCE_ISSUE_DECISION_PROJECT"


class SourceIssueDecisionRefused(ValueError):
    """A decision or its application was refused, named by its own code."""

    def __init__(self, code: str, detail: str):
        super().__init__(detail)
        self.code = code
        self.detail = detail


def _text(value: Any, name: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise SourceIssueDecisionRefused(
            SOURCE_ISSUE_DECISION_MISSING, f"{name} must be a non-empty string.")
    return value.strip()


def _optional_text(value: Any, name: str) -> str | None:
    if value is None:
        return None
    return _text(value, name)


def _ref(value: Any, name: str) -> SourceIssueRef:
    if isinstance(value, SourceIssueRef):
        ref = value
    elif isinstance(value, Mapping):
        try:
            ref = SourceIssueRef(
                document_sha256=value.get("document_sha256"),
                drawing_number=value.get("drawing_number"),
                revision=value.get("revision"),
            )
        except (TypeError, ValueError) as invalid:
            raise SourceIssueDecisionRefused(
                SOURCE_ISSUE_DECISION_INVALID, f"{name}: {invalid}") from invalid
    else:
        raise SourceIssueDecisionRefused(
            SOURCE_ISSUE_DECISION_INVALID,
            f"{name} must be a SourceIssueRef or a mapping (got {value!r}).")
    if not ref.revision:
        raise SourceIssueDecisionRefused(
            SOURCE_ISSUE_DECISION_MISSING,
            f"{name} must state a revision; an exact source issue needs one.")
    return ref


@dataclasses.dataclass(frozen=True)
class SourceIssueDecision:
    """One recorded decision about one drawing's source issues."""
    project_id: str | None
    drawing_number: str
    decision_kind: str
    issue_identities: tuple[SourceIssueRef, ...]
    rationale: str
    evidence: str
    review_revision: int
    reviewer: str
    governing_issue: SourceIssueRef | None = None
    superseded_issue: SourceIssueRef | None = None
    authority_basis: str = AUTHORITY_BASIS_PROJECT_OWNER
    supersedes_decision_id: str | None = None
    decision_id: str | None = None
    recorded_at: str | None = None

    def __post_init__(self) -> None:
        object.__setattr__(
            self, "project_id", _optional_text(self.project_id, "project_id"))
        object.__setattr__(
            self, "drawing_number", _text(self.drawing_number, "drawing_number"))
        if self.decision_kind not in DECISION_KINDS:
            raise SourceIssueDecisionRefused(
                SOURCE_ISSUE_DECISION_INVALID,
                f"decision_kind must be one of {list(DECISION_KINDS)} "
                f"(got {self.decision_kind!r}).")
        if not isinstance(self.issue_identities, tuple) or not self.issue_identities:
            raise SourceIssueDecisionRefused(
                SOURCE_ISSUE_DECISION_MISSING,
                "issue_identities must be a non-empty tuple of exact source issues.")
        refs = tuple(
            _ref(value, f"issue_identities[{index}]")
            for index, value in enumerate(self.issue_identities, start=1)
        )
        keys = [ref.key for ref in refs]
        if len(set(keys)) != len(keys):
            raise SourceIssueDecisionRefused(
                SOURCE_ISSUE_DECISION_CONTRADICTORY,
                "issue_identities names the same exact source issue more than once.")
        if any(ref.drawing_number != self.drawing_number for ref in refs):
            raise SourceIssueDecisionRefused(
                SOURCE_ISSUE_DECISION_SCOPE,
                "every issue_identity must name the decision's own drawing_number.")
        object.__setattr__(self, "issue_identities", refs)
        object.__setattr__(
            self, "governing_issue",
            None if self.governing_issue is None else _ref(
                self.governing_issue, "governing_issue"))
        object.__setattr__(
            self, "superseded_issue",
            None if self.superseded_issue is None else _ref(
                self.superseded_issue, "superseded_issue"))
        object.__setattr__(self, "rationale", _text(self.rationale, "rationale"))
        object.__setattr__(self, "evidence", _text(self.evidence, "evidence"))
        object.__setattr__(self, "reviewer", _text(self.reviewer, "reviewer"))
        object.__setattr__(
            self, "authority_basis", _text(self.authority_basis, "authority_basis"))
        if self.authority_basis not in AUTHORITY_BASES:
            raise SourceIssueDecisionRefused(
                SOURCE_ISSUE_DECISION_INVALID,
                f"authority_basis must be one of {list(AUTHORITY_BASES)} "
                f"(got {self.authority_basis!r}).")
        if isinstance(self.review_revision, bool) or not isinstance(
                self.review_revision, int) or self.review_revision < 0:
            raise SourceIssueDecisionRefused(
                SOURCE_ISSUE_DECISION_INVALID,
                "review_revision must be a non-negative integer.")
        object.__setattr__(
            self, "supersedes_decision_id",
            _optional_text(self.supersedes_decision_id, "supersedes_decision_id"))
        object.__setattr__(
            self, "decision_id", _optional_text(self.decision_id, "decision_id"))
        object.__setattr__(
            self, "recorded_at", _optional_text(self.recorded_at, "recorded_at"))

        scope = {ref.key for ref in refs}
        if self.decision_kind == DECISION_GOVERNING_ISSUE:
            if self.governing_issue is None or self.superseded_issue is not None:
                raise SourceIssueDecisionRefused(
                    SOURCE_ISSUE_DECISION_CONTRADICTORY,
                    "GOVERNING_ISSUE names exactly one governing issue and no superseded one.")
            if self.governing_issue.key not in scope:
                raise SourceIssueDecisionRefused(
                    SOURCE_ISSUE_DECISION_SCOPE,
                    "the governing issue is not among issue_identities.")
        elif self.decision_kind == DECISION_SUPERSEDES:
            if self.governing_issue is None or self.superseded_issue is None:
                raise SourceIssueDecisionRefused(
                    SOURCE_ISSUE_DECISION_CONTRADICTORY,
                    "SUPERSEDES names both the governing and the superseded issue.")
            if self.governing_issue.key == self.superseded_issue.key:
                raise SourceIssueDecisionRefused(
                    SOURCE_ISSUE_DECISION_CONTRADICTORY,
                    "an issue cannot supersede itself.")
            if (self.governing_issue.key not in scope
                    or self.superseded_issue.key not in scope):
                raise SourceIssueDecisionRefused(
                    SOURCE_ISSUE_DECISION_SCOPE,
                    "both issues in a SUPERSEDES decision must be among issue_identities.")
        else:  # UNRESOLVED
            if self.governing_issue is not None or self.superseded_issue is not None:
                raise SourceIssueDecisionRefused(
                    SOURCE_ISSUE_DECISION_CONTRADICTORY,
                    "UNRESOLVED preserves the conflict and names no governing or superseded "
                    "issue.")

    @property
    def issue_keys(self) -> tuple[tuple[str, str, str | None], ...]:
        return tuple(ref.key for ref in self.issue_identities)

    def to_row(self) -> dict[str, Any]:
        """The plain row the repository inserts. Server fields are set by the caller."""
        governing = self.governing_issue
        superseded = self.superseded_issue
        return {
            "project_id": self.project_id,
            "drawing_number": self.drawing_number,
            "decision_kind": self.decision_kind,
            "governing_document_id": None,
            "governing_document_sha256": None if governing is None else governing.document_sha256,
            "governing_revision": None if governing is None else governing.revision,
            "superseded_document_id": None,
            "superseded_document_sha256": None if superseded is None else superseded.document_sha256,
            "superseded_revision": None if superseded is None else superseded.revision,
            "issue_identities": [
                {
                    "document_sha256": ref.document_sha256,
                    "drawing_number": ref.drawing_number,
                    "revision": ref.revision,
                }
                for ref in self.issue_identities
            ],
            "rationale": self.rationale,
            "evidence": self.evidence,
            "review_revision": self.review_revision,
            "reviewer": self.reviewer,
            "authority_basis": self.authority_basis,
            "supersedes_decision_id": self.supersedes_decision_id,
        }

    @classmethod
    def from_row(cls, row: Mapping[str, Any]) -> "SourceIssueDecision":
        if not isinstance(row, Mapping):
            raise TypeError("a decision row must be a mapping.")
        identities = row.get("issue_identities") or ()
        if isinstance(identities, str):
            import json

            identities = json.loads(identities)
        def _ref_from(prefix: str) -> SourceIssueRef | None:
            sha = row.get(f"{prefix}_document_sha256")
            revision = row.get(f"{prefix}_revision")
            if sha is None and revision is None:
                return None
            return SourceIssueRef(
                document_sha256=sha, drawing_number=row.get("drawing_number"),
                revision=revision,
            )
        return cls(
            project_id=row.get("project_id"),
            drawing_number=row.get("drawing_number"),
            decision_kind=row.get("decision_kind"),
            issue_identities=tuple(_ref(value, "issue_identities") for value in identities),
            rationale=row.get("rationale"),
            evidence=row.get("evidence"),
            review_revision=row.get("review_revision"),
            reviewer=row.get("reviewer"),
            governing_issue=_ref_from("governing"),
            superseded_issue=_ref_from("superseded"),
            authority_basis=row.get("authority_basis") or AUTHORITY_BASIS_PROJECT_OWNER,
            supersedes_decision_id=row.get("supersedes_decision_id"),
            decision_id=str(row["id"]) if row.get("id") is not None else None,
            recorded_at=(
                None if row.get("recorded_at") is None else str(row.get("recorded_at"))),
        )


@dataclasses.dataclass(frozen=True)
class SourceIssueDecisionResolution:
    """The result of applying recorded decisions to one drawing's exact issues."""
    status: str
    issue: SourceIssueIdentity | None
    identity_status: str
    applicability_status: str
    decision: SourceIssueDecision | None = None
    alternatives: tuple[SourceIssueIdentity, ...] = ()
    detail: str = ""

    def __post_init__(self) -> None:
        if self.status not in SOURCE_ISSUE_STATUSES:
            raise ValueError(f"status must be one of {list(SOURCE_ISSUE_STATUSES)}.")
        if self.identity_status not in SOURCE_ISSUE_STATUSES:
            raise ValueError(
                f"identity_status must be one of {list(SOURCE_ISSUE_STATUSES)}.")
        if self.applicability_status not in SOURCE_ISSUE_STATUSES:
            raise ValueError(
                f"applicability_status must be one of {list(SOURCE_ISSUE_STATUSES)}.")

    @property
    def resolved(self) -> bool:
        return self.status == SOURCE_ISSUE_CURRENT and self.issue is not None


def _unverified(detail: str, *, decision: SourceIssueDecision | None = None,
                alternatives: Sequence[SourceIssueIdentity] = ()) -> SourceIssueDecisionResolution:
    return SourceIssueDecisionResolution(
        status=SOURCE_ISSUE_UNVERIFIED, issue=None,
        identity_status=SOURCE_ISSUE_UNVERIFIED,
        applicability_status=SOURCE_ISSUE_UNVERIFIED,
        decision=decision, alternatives=tuple(alternatives), detail=detail,
    )


def _from_register(resolution: SourceIssueResolution) -> SourceIssueDecisionResolution:
    status = resolution.status
    return SourceIssueDecisionResolution(
        status=status,
        issue=resolution.issue,
        identity_status=(SOURCE_ISSUE_CURRENT if status == SOURCE_ISSUE_CURRENT
                         else SOURCE_ISSUE_UNVERIFIED),
        applicability_status=(SOURCE_ISSUE_CURRENT if status == SOURCE_ISSUE_CURRENT
                              else SOURCE_ISSUE_UNVERIFIED),
        alternatives=resolution.alternatives,
        detail=resolution.detail,
    )


def resolve_with_decisions(
    register: SourceIssueRegister,
    *,
    project_id: str | None,
    drawing_number: str,
    pinned_issue: SourceIssueIdentity | None,
    issues: Sequence[SourceIssueIdentity],
    decisions: Sequence[SourceIssueDecision],
    source_set_revision: int | None,
) -> SourceIssueDecisionResolution:
    """Apply at most ONE applicable recorded decision to the exact issues under evaluation.

    No decision -> the register's own resolution (the existing conflict behaviour). A decision
    is applicable only when its project, drawing and revision match AND its issue_identities
    exactly equal the issues under evaluation. Anything ambiguous, stale, contradictory or out
    of scope fails closed as UNVERIFIED.
    """
    if not isinstance(register, SourceIssueRegister):
        raise TypeError("register must be a SourceIssueRegister.")
    if not isinstance(drawing_number, str) or not drawing_number.strip():
        raise ValueError("drawing_number must be a non-empty string.")
    current = tuple(issues)
    current_keys = {issue.key for issue in current}

    # A decision for another project is never applied here.
    for decision in decisions:
        if decision.project_id is not None and project_id is not None \
                and decision.project_id != project_id:
            return _unverified(
                "a supplied decision belongs to another project; it is not applied.",
                decision=decision, alternatives=current)

    applicable = tuple(
        decision for decision in decisions
        if decision.drawing_number == drawing_number
        and (project_id is None or decision.project_id in (None, project_id))
    )
    if not applicable:
        if pinned_issue is not None:
            return _from_register(register.resolve_for(pinned_issue))
        return _from_register(register.resolve(drawing_number, "", None))

    if source_set_revision is None:
        return _unverified(
            "no source-set revision was supplied; a recorded decision is not applied "
            "without the revision it was made against.",
            alternatives=current)
    current_revision = tuple(
        decision for decision in applicable
        if decision.review_revision == source_set_revision)
    if not current_revision:
        return _unverified(
            f"no source-issue decision applies to source-set revision "
            f"{source_set_revision}; a stale decision is never used.",
            alternatives=current)
    if len(current_revision) > 1:
        return _unverified(
            "more than one source-issue decision applies to this drawing at this revision; "
            "contradictory decisions are not resolved.",
            alternatives=current)
    decision = current_revision[0]

    if set(decision.issue_keys) != current_keys:
        return _unverified(
            "the decision's issue_identities do not exactly match the source issues under "
            "evaluation; an issue outside the decision's scope cannot inherit its outcome.",
            decision=decision, alternatives=current)

    if decision.decision_kind == DECISION_UNRESOLVED:
        return _unverified(
            "the recorded decision explicitly leaves the source-issue conflict UNRESOLVED.",
            decision=decision, alternatives=current)

    governing = next(
        (issue for issue in current
         if decision.governing_issue is not None
         and issue.key == decision.governing_issue.key),
        None,
    )
    if governing is None:
        return _unverified(
            "the decision's governing issue is not one of the exact issues under evaluation.",
            decision=decision, alternatives=current)

    if decision.decision_kind == DECISION_SUPERSEDES:
        superseded = next(
            (issue for issue in current
             if issue.key == decision.superseded_issue.key), None)
        if superseded is None:
            return _unverified(
                "the decision's superseded issue is not one of the exact issues under "
                "evaluation.", decision=decision, alternatives=current)
        if superseded.key == governing.key:
            return _unverified(
                "a supersession decision cannot name the same issue as both governing and "
                "superseded.", decision=decision, alternatives=current)

    return SourceIssueDecisionResolution(
        status=SOURCE_ISSUE_CURRENT,
        issue=governing,
        identity_status=SOURCE_ISSUE_CURRENT,
        applicability_status=SOURCE_ISSUE_CURRENT,
        decision=decision,
        alternatives=current,
        detail=(
            f"source issue {governing.revision!r} is established as governing for drawing "
            f"{drawing_number!r} by recorded decision {decision.decision_id or '(in-memory)'} "
            f"at revision {decision.review_revision}."
        ),
    )
