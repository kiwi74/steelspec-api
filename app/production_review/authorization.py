"""
Milestone J19 (as amended by M1.1.1) — WHICH PROJECT AN AUTHENTICATED USER MAY SEE.

One rule, stated once, applied server-side, before anything is read:

    any authenticated SteelSpec workspace user may see every project.

M1.1.1 REPLACES THE OWNER-ONLY RULE. J19 originally restated the database's
old row-level-security predicate (`projects.user_id = auth.uid()`) in code, so an
authenticated user could reach only projects they owned. The approved M1.1
workspace model deliberately removes that per-project comparison: project
assignments, invitations and individual ownership are not access barriers inside
one SteelSpec workspace. The rule is now WORKSPACE MEMBERSHIP, not ownership.

WHAT IS NOT REMOVED
===================
Authentication is unchanged. `authorize_project` still accepts only the
`ReviewerIdentity` that `verify_access_token` produced, and it still refuses an
identity that names no user. Project existence is unchanged: the caller loads the
row by id and a row that is absent (or that names no project id) is refused with
`ACCESS_PROJECT_UNKNOWN` rather than treated as an empty project. The rest of the
package keeps every binding and integrity control it had — the decision is still
a pure function of two values, so no query parameter, form field, header, cookie
or request body can reach it.

WHY THE RULE IS RESTATED HERE AT ALL
====================================
The server talks to PostgreSQL with the service-role key, and the service-role
key BYPASSES row-level security. An authenticated server request would otherwise
be subject to no access rule at all: the database would hand back any project it
was asked for, so the workspace rule has to hold in the process that asks. This
is not a second authentication system and it invents no role, membership, share
or organisation: "authenticated" is the one fact the token establishes.

WHAT CHANGED, AND WHY THE OLD CODES ARE GONE
============================================
`ACCESS_NOT_OWNER` and `ACCESS_PROJECT_OWNER_UNKNOWN` no longer exist. A refusal
code that can never be returned is worse than no code at all: it invites a reader
to believe an ownership comparison still happens. The two remaining refusals are
about the facts the new rule actually needs — an established identity and an
existing project row — and every other outcome is `ACCESS_ALLOWED`.

FAIL-CLOSED
===========
An unidentified caller and a project that was not loaded are different refusals
with different codes, and neither is "allowed". An absent identity is never
treated as "no one to compare against", and a row that names no project is never
treated as an anonymous project.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass

from app.production_review.identity import ReviewerIdentity

__all__ = [
    "ACCESS_ALLOWED",
    "ACCESS_NOT_SHARED",
    "ACCESS_PROJECT_UNKNOWN",
    "ACCESS_UNIDENTIFIED",
    "AccessDecision",
    "authorize_project",
]

ACCESS_ALLOWED = "ACCESS_ALLOWED"
ACCESS_UNIDENTIFIED = "ACCESS_UNIDENTIFIED"
ACCESS_PROJECT_UNKNOWN = "ACCESS_PROJECT_UNKNOWN"
# Only returned when the workspace rule is switched on (app/workspace_access.py): the person is
# neither the project's creator nor in a workspace the project is shared with.
ACCESS_NOT_SHARED = "ACCESS_NOT_SHARED"

PROJECT_ID_COLUMN = "id"


@dataclass(frozen=True)
class AccessDecision:
    """Whether this authenticated user may see this project, and why not when not.

    A decision is never partial: `allowed` is True only for `ACCESS_ALLOWED`, and
    every other code is a refusal a caller must act on by reading nothing.
    """

    allowed: bool
    code: str
    detail: str
    project_id: str | None


def _text(value) -> str | None:
    """The value when it is a non-empty string, else None. Never coerced: an id
    that is not a string is not an identity, and `None`/`0`/`""` name nobody."""
    if isinstance(value, str) and value.strip():
        return value
    return None


def authorize_project(identity, project_row, workspace_access=None) -> AccessDecision:
    """May `identity` see `project_row`?

    `identity` is a `ReviewerIdentity` — which only `verify_access_token`
    produces — and `project_row` is the row that was loaded from the project
    store. Under the M1.1 workspace model, every authenticated identity may see
    every existing project; the only questions left are whether an identity was
    established and whether a project row was actually loaded.

    The reviewer's id is still required: it is what the authenticated HTTP
    boundary records as the reviewer on every write, and it is never taken from
    the request. The project's recorded owner is still preserved on the row (and
    is what the storage namespace and audit history use), but it is no longer an
    access predicate.
    """
    if not isinstance(identity, ReviewerIdentity):
        return AccessDecision(
            allowed=False,
            code=ACCESS_UNIDENTIFIED,
            detail=(
                "no reviewer identity was established for this request, so no project can be "
                "shown — access is decided from an established identity, never from a request."
            ),
            project_id=None,
        )
    reviewer_id = _text(identity.user_id)
    if reviewer_id is None:
        return AccessDecision(
            allowed=False,
            code=ACCESS_UNIDENTIFIED,
            detail="the established identity names no user, so it identifies no reviewer.",
            project_id=None,
        )

    if not isinstance(project_row, Mapping):
        return AccessDecision(
            allowed=False,
            code=ACCESS_PROJECT_UNKNOWN,
            detail="no project was loaded, so there is nothing this reviewer may be shown.",
            project_id=None,
        )

    project_id = _text(project_row.get(PROJECT_ID_COLUMN))
    if project_id is None:
        # A row without an id is not a project this service can address. It is
        # refused rather than admitted as an anonymous project: the binding and
        # every downstream read are keyed by that id.
        return AccessDecision(
            allowed=False,
            code=ACCESS_PROJECT_UNKNOWN,
            detail=(
                "the loaded project row names no project id, so there is no project this "
                "reviewer may be shown."
            ),
            project_id=None,
        )

    if workspace_access is not None:
        # The workspace rule is on: the database said whether this person may open this project.
        # Anything but an explicit True is a refusal.
        if getattr(workspace_access, "allowed", None) is not True:
            return AccessDecision(
                allowed=False,
                code=ACCESS_NOT_SHARED,
                detail=(
                    "this project was not created by the caller and is not shared with a "
                    "workspace the caller belongs to."
                ),
                project_id=None,
            )
        return AccessDecision(
            allowed=True,
            code=ACCESS_ALLOWED,
            detail=(
                "the caller created this project or belongs to a workspace it is shared with."
            ),
            project_id=project_id,
        )

    return AccessDecision(
        allowed=True,
        code=ACCESS_ALLOWED,
        detail=(
            "the caller is an authenticated SteelSpec workspace member; workspace members "
            "may see every project."
        ),
        project_id=project_id,
    )
