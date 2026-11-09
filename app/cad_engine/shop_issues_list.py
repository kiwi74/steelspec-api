"""Shop issues list: the questions that stand between a draft package and one
that can go for engineer approval, who may answer each, and what an answer means.

Pure standard library. Nothing here changes a design value, grants approval or
grants fabrication permission. An answer is recorded with who gave it, in what
role, and how far that role is trusted; the package stays "FOR ENGINEER
APPROVAL" whatever is answered.

Decisions this module encodes (Chad, 9 Nov 2026):
  1. Quantity and the fabrication mark scheme are Blair's call (FABRICATOR).
  2. Blair is on the fabricator role list. Anyone not on the list who answers
     as a fabricator is recorded but not authoritative.
  3. Engineer answers are recorded taps for now: recorded, never authoritative.

The role list is passed in by the caller; with an empty list nothing is
authoritative. Ownership of a field is NOT inferred: an unknown field routes
to UNRESOLVED.
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field, replace
from typing import Iterable, Mapping, Sequence

# --- owners ----------------------------------------------------------------
OWNER_FABRICATOR = "FABRICATOR"
OWNER_ENGINEER = "ENGINEER"
OWNER_USER = "USER"  # the person using the app; confirms what the drawings already say
OWNER_UNRESOLVED = "UNRESOLVED"
OWNERS = (OWNER_FABRICATOR, OWNER_ENGINEER, OWNER_USER, OWNER_UNRESOLVED)

# Explicit ownership overlay. Source: Chad, 9 Nov 2026 (quantity and marks to
# Blair). Fields not listed route to UNRESOLVED; nothing is guessed.
OWNERSHIP = {
    # fabricator-owned manufacturing / shop choices
    "fabrication_mark": OWNER_FABRICATOR,
    "orientation": OWNER_FABRICATOR,
    "slot_cutout": OWNER_FABRICATOR,
    "quantity": OWNER_FABRICATOR,
    "mark_scheme": OWNER_FABRICATOR,
    "end_basis": OWNER_FABRICATOR,
    "practice_rules": OWNER_FABRICATOR,
    "steel_scope": OWNER_FABRICATOR,
    "reading_confirmation": OWNER_FABRICATOR,
    "bolt_grade_unprinted": OWNER_FABRICATOR,  # rule R4 (assume per practice, flag)
    # design facts: the engineer or designer
    "section": OWNER_ENGINEER,
    "grade": OWNER_ENGINEER,
    "length": OWNER_ENGINEER,
    "bolt_grade": OWNER_ENGINEER,
    "bolt_size": OWNER_ENGINEER,
    "stair_geometry": OWNER_ENGINEER,
    "member_type": OWNER_ENGINEER,
    "engineering_approval": OWNER_ENGINEER,
    # things the drawings already state; the user confirms the match
    "roof_pitch_match": OWNER_USER,
}

# --- statuses ---------------------------------------------------------------
STATUS_OPEN = "OPEN"
STATUS_ANSWERED = "ANSWERED"
STATUS_REFERRED = "REFERRED"
STATUS_WITHDRAWN = "WITHDRAWN"

STANDING_NONE = "NONE"
STANDING_AUTHORITATIVE = "AUTHORITATIVE"
STANDING_RECORDED_ONLY = "RECORDED_ONLY"  # recorded, not authoritative

IDENTITY_ROLE_LIST = "ROLE_LIST_MEMBER"
IDENTITY_NOT_ON_LIST = "NOT_ON_ROLE_LIST"
IDENTITY_EXTERNAL = "EXTERNAL_UNVERIFIED"
IDENTITY_NOT_RECORDED = "NOT_RECORDED"

PACKAGE_STATUS = "FOR ENGINEER APPROVAL"


class IssueError(ValueError):
    def __init__(self, code: str, message: str):
        super().__init__(f"{code}: {message}")
        self.code = code


def route_owner(field_name: str) -> str:
    """Owner of a question about this field. Unknown fields are UNRESOLVED."""
    return OWNERSHIP.get(str(field_name or ""), OWNER_UNRESOLVED)


# --- records -----------------------------------------------------------------
@dataclass(frozen=True)
class RoleList:
    """Trusted fabricator role holders, supplied by the caller (not inferred)."""

    fabricators: frozenset = frozenset()

    @staticmethod
    def of(*names: str) -> "RoleList":
        return RoleList(frozenset(_norm(n) for n in names if _norm(n)))

    def is_fabricator(self, name: str) -> bool:
        return _norm(name) in self.fabricators


def _norm(name) -> str:
    return " ".join(str(name or "").lower().split())


@dataclass(frozen=True)
class Option:
    key: str
    label: str


@dataclass(frozen=True)
class Answer:
    issue_id: str
    answered_by: str
    claimed_role: str  # FABRICATOR | ENGINEER | USER
    identity_status: str
    answer_key: str
    note: str
    answered_at: str  # caller supplied; no clock here
    standing: str
    applied: bool  # False when recorded but not applied (wrong owner)
    # structural guarantees
    approval_status: str = "NOT_AN_APPROVAL"
    fabrication_permission_granted: bool = False
    changes_design_value: bool = False

    def __post_init__(self):
        if (self.approval_status != "NOT_AN_APPROVAL"
                or self.fabrication_permission_granted
                or self.changes_design_value):
            raise IssueError("ANSWER_CANNOT_APPROVE",
                             "an answer is never an approval, a permission or a design value")

    def as_mapping(self) -> dict:
        return {
            "issue_id": self.issue_id, "answered_by": self.answered_by,
            "claimed_role": self.claimed_role, "identity_status": self.identity_status,
            "answer_key": self.answer_key, "note": self.note,
            "answered_at": self.answered_at, "standing": self.standing,
            "applied": self.applied, "approval_status": self.approval_status,
            "fabrication_permission_granted": self.fabrication_permission_granted,
            "changes_design_value": self.changes_design_value,
        }


@dataclass(frozen=True)
class Issue:
    issue_id: str
    title: str
    question: str
    entity: str
    field: str
    owner: str
    why_blocking: str
    blocking: bool
    options: tuple = ()
    evidence: tuple = ()  # file names / sheet refs
    affects: tuple = ()  # sheets or schedules
    source: str = ""
    status: str = STATUS_OPEN
    answers: tuple = ()  # history, oldest first

    @property
    def standing(self) -> str:
        cur = self.current_answer
        return cur.standing if cur is not None and cur.applied else STANDING_NONE

    @property
    def current_answer(self):
        applied = [a for a in self.answers if a.applied]
        return applied[-1] if applied else None

    def as_mapping(self) -> dict:
        return {
            "issue_id": self.issue_id, "title": self.title, "question": self.question,
            "entity": self.entity, "field": self.field, "owner": self.owner,
            "why_blocking": self.why_blocking, "blocking": self.blocking,
            "options": [{"key": o.key, "label": o.label} for o in self.options],
            "evidence": list(self.evidence), "affects": list(self.affects),
            "source": self.source, "status": self.status, "standing": self.standing,
            "answers": [a.as_mapping() for a in self.answers],
        }


def issue_id_for(source: str, entity: str, field_name: str, kind: str = "") -> str:
    """Deterministic id: same gap, same id. No clock, no UUID."""
    raw = "|".join(str(x) for x in (source, entity, field_name, kind))
    return "ISS-" + hashlib.sha256(raw.encode("utf-8")).hexdigest()[:10].upper()


def new_issue(*, title: str, question: str, entity: str, field: str, why_blocking: str,
              options: Sequence = (), evidence: Iterable[str] = (), affects: Iterable[str] = (),
              source: str = "", kind: str = "", blocking: bool = True,
              owner: str | None = None) -> Issue:
    for name, val in (("title", title), ("question", question), ("entity", entity),
                      ("field", field), ("why_blocking", why_blocking)):
        if not str(val or "").strip():
            raise IssueError("ISSUE_INCOMPLETE", f"{name} is required")
    opts = tuple(o if isinstance(o, Option) else Option(str(o[0]), str(o[1])) for o in options)
    keys = [o.key for o in opts]
    if len(set(keys)) != len(keys):
        raise IssueError("ISSUE_OPTIONS_DUPLICATE", "option keys must be unique")
    routed = route_owner(field)
    if owner is None:
        owner = routed
    elif owner not in OWNERS:
        raise IssueError("ISSUE_OWNER_INVALID", f"unknown owner {owner!r}")
    elif routed != OWNER_UNRESOLVED and owner != routed:
        raise IssueError("ISSUE_OWNER_CONFLICT",
                         f"field {field!r} is owned by {routed}, not {owner}")
    return Issue(
        issue_id=issue_id_for(source, entity, field, kind), title=title, question=question,
        entity=entity, field=field, owner=owner, why_blocking=why_blocking, blocking=bool(blocking),
        options=opts, evidence=tuple(evidence), affects=tuple(affects), source=source)


# --- answering ---------------------------------------------------------------
def record_answer(issue: Issue, *, answered_by: str, claimed_role: str, answer_key: str,
                  roles: RoleList, note: str = "", answered_at: str = "",
                  identity_status: str | None = None) -> Issue:
    """Return a new Issue with the answer recorded. Never mutates; never approves.

    Standing rules:
      * FABRICATOR answering a FABRICATOR issue: AUTHORITATIVE only if the answerer
        is on the role list, otherwise RECORDED_ONLY.
      * ENGINEER answering an ENGINEER issue: always RECORDED_ONLY (recorded tap).
      * USER answering a USER issue: RECORDED_ONLY (a confirmation, not an authority).
      * Any other pairing is kept in the history but not applied; issue -> REFERRED.
      * UNRESOLVED issues are not applied by anyone; they are referred.
    """
    if issue.status == STATUS_WITHDRAWN:
        raise IssueError("ISSUE_WITHDRAWN", "issue was withdrawn")
    if claimed_role not in (OWNER_FABRICATOR, OWNER_ENGINEER, OWNER_USER):
        raise IssueError("ANSWER_ROLE_INVALID", f"unknown role {claimed_role!r}")
    if not str(answered_by or "").strip():
        raise IssueError("ANSWER_INCOMPLETE", "answered_by is required")
    allowed = {o.key for o in issue.options}
    if issue.options and answer_key not in allowed and answer_key != "OTHER":
        raise IssueError("ANSWER_NOT_AN_OPTION", f"{answer_key!r} is not an option")
    if answer_key == "OTHER" and not str(note or "").strip():
        raise IssueError("ANSWER_NOTE_REQUIRED", "an OTHER answer needs a note")
    if not issue.options and not str(answer_key or "").strip():
        raise IssueError("ANSWER_INCOMPLETE", "answer is required")

    if identity_status is None:
        if claimed_role == OWNER_FABRICATOR:
            identity_status = (IDENTITY_ROLE_LIST if roles.is_fabricator(answered_by)
                               else IDENTITY_NOT_ON_LIST)
        else:
            identity_status = IDENTITY_NOT_ON_LIST
    if identity_status not in (IDENTITY_ROLE_LIST, IDENTITY_NOT_ON_LIST,
                               IDENTITY_EXTERNAL, IDENTITY_NOT_RECORDED):
        raise IssueError("ANSWER_IDENTITY_INVALID", f"unknown identity status {identity_status!r}")
    if identity_status == IDENTITY_ROLE_LIST and not (
            claimed_role == OWNER_FABRICATOR and roles.is_fabricator(answered_by)):
        raise IssueError("ANSWER_IDENTITY_INVALID", "role-list identity needs a role-list fabricator")

    applied = claimed_role == issue.owner and issue.owner != OWNER_UNRESOLVED
    if identity_status in (IDENTITY_EXTERNAL, IDENTITY_NOT_RECORDED):
        applied = False  # unverified respondents are referred, never applied
    standing = STANDING_NONE
    if applied:
        if (issue.owner == OWNER_FABRICATOR and identity_status == IDENTITY_ROLE_LIST):
            standing = STANDING_AUTHORITATIVE
        else:
            standing = STANDING_RECORDED_ONLY
    ans = Answer(issue_id=issue.issue_id, answered_by=str(answered_by), claimed_role=claimed_role,
                 identity_status=identity_status, answer_key=str(answer_key), note=str(note or ""),
                 answered_at=str(answered_at or ""), standing=standing, applied=applied)
    return replace(issue, answers=issue.answers + (ans,),
                   status=STATUS_ANSWERED if applied else STATUS_REFERRED)


def withdraw(issue: Issue) -> Issue:
    return replace(issue, status=STATUS_WITHDRAWN)


# --- summary ---------------------------------------------------------------
def summarise(issues: Sequence[Issue]) -> dict:
    live = [i for i in issues if i.status != STATUS_WITHDRAWN]
    waiting = [i for i in live if i.status in (STATUS_OPEN, STATUS_REFERRED)]
    by_owner = {o: 0 for o in OWNERS}
    for i in waiting:
        by_owner[i.owner] += 1
    return {
        "total": len(live),
        "waiting": len(waiting),
        "blocking_waiting": sum(1 for i in waiting if i.blocking),
        "waiting_by_owner": by_owner,
        "answered_authoritative": sum(1 for i in live if i.standing == STANDING_AUTHORITATIVE),
        "answered_recorded_only": sum(1 for i in live if i.standing == STANDING_RECORDED_ONLY),
        "referred": sum(1 for i in live if i.status == STATUS_REFERRED),
        "package_status": PACKAGE_STATUS,
        "note": "Answers never change a design value or grant approval; "
                "the package stays FOR ENGINEER APPROVAL.",
    }


def sort_issues(issues: Iterable[Issue]) -> list:
    order = {o: n for n, o in enumerate(OWNERS)}
    return sorted(issues, key=lambda i: (not i.blocking, order[i.owner], i.issue_id))


def issues_as_json(issues: Sequence[Issue]) -> str:
    return json.dumps({"summary": summarise(issues),
                       "issues": [i.as_mapping() for i in sort_issues(issues)]},
                      indent=1, sort_keys=True)


# --- generation from the position register ------------------------------------
END_BASIS_OPTIONS = (
    ("CENTRELINE", "Grid centreline to grid centreline"),
    ("COLUMN_FACE", "Column face to column face"),
    ("CONNECTION_POINT", "Connection point to connection point"),
)


def issues_from_register(register: Mapping, *, source: str = "position-register") -> list:
    """Build the questions the position register leaves open.

    Reads: entries (confidence, instance, mark, open_question, evidence_crop),
    roof_pitches. One global end-basis question, one per LOW entry, one per
    roof pitch to confirm. Observations (bolts, scope, rules) are added with
    `issues_from_observations`.
    """
    out = []
    entries = list(register.get("entries") or [])
    if entries:
        out.append(new_issue(
            title="Where does each cut length start and stop?",
            question="Cut lengths depend on where a member's ends are measured to. Which basis does the shop use?",
            entity="job", field="end_basis", kind="global",
            why_blocking="Every scaled length is read at one of three possible ends; none can be firm until this is answered.",
            options=END_BASIS_OPTIONS, affects=("member schedule", "arrangement plan", "member sheets"),
            source=source))
    for e in entries:
        if str(e.get("confidence", "")).upper() != "LOW":
            continue
        inst = str(e.get("instance") or e.get("mark") or "?")
        crop = e.get("evidence_crop")
        out.append(new_issue(
            title=f"Check the position of {inst}",
            question=str(e.get("open_question") or f"Confirm or correct where {inst} sits."),
            entity=inst, field="reading_confirmation", kind=inst,
            why_blocking="Low-confidence reading: the run is drawn dashed and cannot be used until confirmed.",
            options=(("CORRECT", "The drawn position is right"),
                     ("CORRECTED", "It is different (add the right ends)"),
                     ("NOT_A_MEMBER", "Not a steel member / ignore")),
            evidence=(crop,) if crop else (), affects=("arrangement plan",), source=source))
    for r in register.get("roof_pitches") or []:
        deg = r.get("pitch_deg")
        if "PRINTED" not in str(r.get("status", "")) or "NOT_MATCHED" in str(r.get("status", "")) \
                or "NOT_YET_MATCHED" in str(r.get("status", "")):
            continue
        roof = str(r.get("roof") or "roof")
        out.append(new_issue(
            title=f"Is {deg} degrees the pitch of this roof?",
            question=f"The architect's roof plan prints {deg} degrees for the {roof}. Is that the roof these members frame?",
            entity=roof, field="roof_pitch_match", kind=f"{deg}",
            why_blocking="Hip lengths are plan length plus rise at this pitch; the match is by position only.",
            options=(("YES", "Yes, that is the roof"), ("NO", "No, a different roof"),
                     ("ASK", "Not sure, ask")),
            affects=("member schedule", "arrangement plan"), source=source))
    return out


def issues_from_observations(observations: Sequence[Mapping], *, source: str = "package") -> list:
    """Each observation: entity, field, title, question, why_blocking, options?,
    evidence?, affects?, kind?, blocking? (all plain data)."""
    out = []
    for o in observations:
        out.append(new_issue(
            title=o["title"], question=o["question"], entity=o["entity"], field=o["field"],
            why_blocking=o["why_blocking"], options=o.get("options", ()),
            evidence=o.get("evidence", ()), affects=o.get("affects", ()),
            kind=o.get("kind", ""), blocking=o.get("blocking", True), source=source))
    return out
