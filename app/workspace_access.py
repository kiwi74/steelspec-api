"""WHICH PROJECTS A SIGNED-IN PERSON MAY OPEN, once projects belong to workspaces.

The engine's server reaches the database with the service role, which bypasses row-level
security, so the rule the database applies has to be asked for here too. The database's own
function ``public.project_access(who, pid)`` (supabase/migrations/20261201010000_project_sharing.sql
in the front-end repository) answers it, so the engine and the database apply ONE rule:

    a person may open a project they created, or one that its creator shared with a
    workspace the person belongs to.

It also returns the roles the person holds in that workspace (owner, fabricator, checker,
approver), established by the database, never by a request. Nothing in this module invents a role.

OFF BY DEFAULT, ON BY AN EXPLICIT SWITCH
========================================
M1.1.1 let any signed-in person open any project. That rule predates workspaces. This module is the
replacement, but it changes who can reach existing projects, so it is switched on by the operator
with ``STEELSPEC_PROJECT_ACCESS=workspace`` AFTER the sharing migration has been applied (otherwise
every project would be refused). Until then behaviour is exactly what it was.

FAIL-CLOSED
===========
When the rule is on, a failure to ask the database is a refusal (HTTP 503), never an allow. An
answer that is not exactly ``allowed is True`` is a refusal. A project the function does not know
is a 404.
"""

from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass

__all__ = [
    "AccessCheckUnavailable",
    "ENV_VAR",
    "RESOLVE_ROLES",
    "SIGNOFF_ROLES",
    "SignoffLogUnavailable",
    "record_signoff",
    "signoff_permitted",
    "MODEL_WORKSPACE",
    "WORKSPACE_ROLES",
    "WorkspaceAccess",
    "read_workspace_access",
    "workspace_access_enabled",
]

ENV_VAR = "STEELSPEC_PROJECT_ACCESS"
MODEL_WORKSPACE = "workspace"

#: The database's own role vocabulary (enum public.workspace_role), in its own order.
WORKSPACE_ROLES: tuple[str, ...] = ("owner", "fabricator", "checker", "approver")


def workspace_access_enabled() -> bool:
    """True only for the exact opt-in value ``workspace``; absent or anything else is OFF."""
    return os.environ.get(ENV_VAR, "").strip().lower() == MODEL_WORKSPACE


class AccessCheckUnavailable(Exception):
    """The database could not be asked, so no project can be shown."""


@dataclass(frozen=True)
class WorkspaceAccess:
    """What the database said about one person and one project."""

    allowed: bool
    is_creator: bool
    workspace_id: str | None
    roles: tuple[str, ...]

    def holds_any(self, *wanted: str) -> bool:
        """Whether the person holds at least one of the named roles in the project's workspace."""
        return any(role in self.roles for role in wanted)


def _roles(value) -> tuple[str, ...]:
    if not isinstance(value, (list, tuple)):
        return ()
    held = {role for role in value if isinstance(role, str) and role in WORKSPACE_ROLES}
    return tuple(role for role in WORKSPACE_ROLES if role in held)


def read_workspace_access(client, user_id: str, project_id: str) -> WorkspaceAccess | None:
    """Ask the database. ``None`` means it does not know the project.

    Raises ``AccessCheckUnavailable`` if the question cannot be answered; the caller must treat
    that as a refusal.
    """
    if not (isinstance(user_id, str) and user_id.strip() and isinstance(project_id, str) and project_id.strip()):
        raise AccessCheckUnavailable("a person and a project are both needed to check access.")
    try:
        result = client.rpc("project_access", {"who": user_id, "pid": project_id}).execute()
    except Exception as exc:  # any failure to ask is a refusal, not a guess
        raise AccessCheckUnavailable("the project access check could not be run.") from exc
    rows = getattr(result, "data", None)
    if rows is None or rows == []:
        return None
    row = rows[0] if isinstance(rows, list) else rows
    if not isinstance(row, Mapping):
        raise AccessCheckUnavailable("the project access check answered in an unexpected shape.")
    workspace_id = row.get("workspace_id")
    return WorkspaceAccess(
        allowed=row.get("allowed") is True,
        is_creator=row.get("is_creator") is True,
        workspace_id=workspace_id if isinstance(workspace_id, str) and workspace_id else None,
        roles=_roles(row.get("roles")),
    )


# --------------------------------------------------------------------------------------
# Who may sign off, and the record of who did
# --------------------------------------------------------------------------------------
#: Roles whose holders may record a decision about the drawings (confirmed by Chad, 2 Dec 2026; the project's
#: creator may always do so). ``owner`` is the workspace administrator role and does not by itself
#: allow signing off.
SIGNOFF_ROLES: tuple[str, ...] = ("fabricator", "checker", "approver")
#: Roles whose holders may resolve a connection. Chad, 2 Dec 2026: the person who made the project is very
#: likely the fabricator and may sign off and resolve if confident, so a fabricator may resolve as well as
#: a checker or approver. ``owner`` alone (the administrator role) may not.
RESOLVE_ROLES: tuple[str, ...] = ("fabricator", "checker", "approver")


class SignoffLogUnavailable(Exception):
    """The sign-off could not be written down, so it must not run."""


def signoff_permitted(access: WorkspaceAccess, roles: tuple[str, ...]) -> bool:
    """The project's creator, or a holder of at least one of ``roles`` in its workspace."""
    return access.allowed is True and (access.is_creator or access.holds_any(*roles))


def record_signoff(client, project_id: str, user_id: str, access: WorkspaceAccess, route: str) -> None:
    """Write who is signing off, in what roles, on which step, BEFORE the step runs.

    The person is the verified signed-in identity and the roles are the database's, both passed in
    by the caller, never read from a request. Raises ``SignoffLogUnavailable`` if the row cannot be
    written. (It is an attempt log: a step the engine then refuses on its own grounds still has a
    row; the decision tables carry the same verified person in their ``reviewer`` column.)
    """
    row = {
        "project_id": project_id,
        "user_id": user_id,
        "workspace_id": access.workspace_id,
        "roles": list(access.roles),
        "is_creator": access.is_creator,
        "route": route,
    }
    try:
        client.table("production_signoff_log").insert(row).execute()
    except Exception as exc:
        raise SignoffLogUnavailable("the sign-off log could not be written.") from exc
