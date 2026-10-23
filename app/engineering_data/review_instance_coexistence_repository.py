"""STAGE 8B — THE STORE FOR COEXISTENCE DECISIONS.

Two operations and nothing else:

    decisions_for_pair(project_id, legacy_instance_id, document_id)   READ
    record_decision(...)                                              WRITE (through the RPC)

THE WRITE IS ONE RPC, AND THAT IS NOT A CONVENIENCE
===================================================
This application speaks PostgREST over HTTP, and PostgREST executes each request in its own
transaction. A transaction-scoped advisory lock issued as its own request would be released
at that request's own commit — it would serialise nothing while looking correct in the
source. So the lock, the head read, the validation and the insert live inside ONE plpgsql
function, and this module reaches it with ONE `rpc(...)` call. Nothing here issues the lock
separately, and nothing here inserts into the table directly: `service_role` holds no INSERT
privilege on it, so the function is the only route in and the lock is unavoidable rather
than merely recommended.

THE READ IS HOW A CALLER LEARNS WHAT IS IN FORCE
================================================
`decisions_for_pair` returns the recorded rows; `app.cad_engine.review_instance_coexistence`
decides what they mean. The rule is not restated here — this module transports, and the rule
refuses malformed histories on its own.

THE STORE'S ABSENCE IS A STATE OF THE DEPLOYMENT
================================================
A deployment whose migration has not been applied raises
`COEXISTENCE_REFUSED_STORE_UNAVAILABLE` from BOTH operations. It is deliberately NOT an empty
result: a reader that cannot answer must not be indistinguishable from one that answered "no
decision", because "no decision" means the legacy refusal stands and "cannot answer" means
nothing was asked of the data at all.

REVIEWER IDENTITY
=================
`reviewer` is a PARAMETER, supplied by the authenticated backend from the verified access
token — never from request-supplied decision data. The database trusts that backend: it sees
only the `service_role` connection and cannot independently establish who the caller is.
That is a property of this architecture, stated rather than papered over.
"""
from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from app.cad_engine.review_instance_coexistence import (
    COEXISTENCE_NO_DECISION,
    DECISION_KINDS,
    CoexistenceDecision,
    CoexistenceOutcome,
    CoexistenceRefused,
    decisions_from_rows,
    effective_decision,
)

__all__ = [
    "COEXISTENCE_REFUSED_STORE_UNAVAILABLE",
    "DECISION_TABLE",
    "RECORD_FUNCTION",
    "CoexistenceRefused",
    "decisions_for_pair",
    "effective_decision_for_pair",
    "record_decision",
]

#: The registry this module reads and the function it writes through, each named once.
DECISION_TABLE = "review_instance_coexistence_decisions"
RECORD_FUNCTION = "record_review_instance_coexistence_decision"

#: The store is not there at all — the migration has not been applied to this deployment.
#: Deliberately distinct from "no decision is recorded", which is a fact about the project.
COEXISTENCE_REFUSED_STORE_UNAVAILABLE = "COEXISTENCE_REFUSED_STORE_UNAVAILABLE"

_FOREIGN_KEY_VIOLATION = "23503"
_CHECK_VIOLATION = "23514"
_RAISED = "P0001"
#: The client's own code for "this table is not in the schema cache".
_UNKNOWN_TABLE_CODE = "PGRST205"
#: PostgreSQL's own `undefined_table`. A REST surface that passes the query through, rather
#: than answering from a schema cache, reports THIS and names the relation it could not find —
#: so the code on its own does not say which store is missing. See `_store_is_absent`.
_UNDEFINED_TABLE = "42P01"


def _client(client):
    """The store to call: the caller's, or the production one, imported on use."""
    if client is not None:
        return client
    from app.supabase_client import supabase

    return supabase


def _rows(response) -> tuple[Mapping[str, Any], ...]:
    data = getattr(response, "data", response)
    if isinstance(data, (list, tuple)):
        return tuple(row for row in data if isinstance(row, Mapping))
    if isinstance(data, Mapping):
        return (data,)
    return ()


def _text(value: Any, name: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{name} must be a non-empty string (got {value!r}).")
    return value


def _described(exc: BaseException) -> str:
    fields = []
    for name in ("code", "message", "details"):
        value = getattr(exc, name, None)
        if value:
            fields.append(str(value))
    return " ".join(fields) or str(exc)


def _store_is_absent(error: BaseException) -> bool:
    """Whether the client's failure says the decision store is not present AT ALL.

    Exactly three shapes of failure say so:

      * the client's own `PGRST205`, or any error whose text names the schema cache — a REST
        surface reporting that it does not know this relation at all;
      * PostgreSQL's `42P01`, `undefined_table` — what a surface reports when it passes the
        query through instead of answering from a cache — but ONLY when the error names the
        relation THIS module reads. A missing relation somewhere else is some other store's
        absence and says nothing about this one.

    Every other failure — a permission error, a transport error, an unexpected code — is left
    to the caller to re-raise unchanged. Reading one of those as an absent store would turn
    "this could not be answered" into "there is nothing here", which is precisely the confusion
    this module exists to prevent.
    """
    code = getattr(error, "code", None)
    described = _described(error)
    lowered = described.lower()
    if code == _UNKNOWN_TABLE_CODE or _UNKNOWN_TABLE_CODE in lowered or "schema cache" in lowered:
        return True
    return code == _UNDEFINED_TABLE and DECISION_TABLE in described


def _absent() -> CoexistenceRefused:
    return CoexistenceRefused(
        COEXISTENCE_REFUSED_STORE_UNAVAILABLE,
        "the coexistence decision store is not present in this deployment (its migration has "
        "not been applied), so no decision could be read or recorded. Nothing was asked of "
        "the data and nothing was written",
    )


def _refusal_from(exc: BaseException) -> CoexistenceRefused | None:
    """The refusal a failed write IS, from the database's own words, or None.

    A failure this module cannot name is re-raised UNCHANGED: inventing a refusal for it would
    be inventing an explanation. The store's absence is checked first, because it is a state
    of the deployment rather than a fact about the decision.
    """
    if _store_is_absent(exc):
        return _absent()
    code = getattr(exc, "code", None)
    message = str(getattr(exc, "message", "") or "")
    if code == _RAISED and message.startswith("COEXISTENCE_REFUSED_"):
        return CoexistenceRefused(message.split(":", 1)[0], message)
    if code == _FOREIGN_KEY_VIOLATION:
        return CoexistenceRefused(
            "COEXISTENCE_REFUSED_ADDRESS",
            "the decision names an instance or a document the database does not have, so it "
            f"was not recorded ({message})",
        )
    if code == _CHECK_VIOLATION:
        return CoexistenceRefused(
            "COEXISTENCE_REFUSED_INVALID_RECORD",
            "the decision does not satisfy the store's own rule, so it was not recorded "
            f"({message})",
        )
    return None


# ======================================================================================
# Reading.
# ======================================================================================
def decisions_for_pair(
    project_id: str,
    legacy_instance_id: str,
    document_id: str,
    *,
    client=None,
) -> tuple[CoexistenceDecision, ...]:
    """Every decision recorded for this pair, oldest first — or none when none is recorded.

    The rows are returned in `recorded_at` order so that a correction follows the decision it
    supersedes, which is how a reader sees the history. Ordering is not interpretation: the
    effective decision is computed by `effective_decision`, over the rows, and never chosen
    from this order.

    An EMPTY tuple means the store answered and holds no decision for this pair — which is
    NOT authority, and not the same statement as an absent store, which raises.
    """
    project = _text(project_id, "project_id")
    instance = _text(legacy_instance_id, "legacy_instance_id")
    document = _text(document_id, "document_id")
    try:
        response = (
            _client(client)
            .table(DECISION_TABLE)
            .select("*")
            .eq("project_id", project)
            .eq("legacy_instance_id", instance)
            .eq("document_id", document)
            .order("recorded_at")
            .execute()
        )
    except Exception as error:  # noqa: BLE001 — the store's ABSENCE is a state, not a fault
        if _store_is_absent(error):
            raise _absent() from error
        raise
    return decisions_from_rows(_rows(response))


def effective_decision_for_pair(
    project_id: str,
    legacy_instance_id: str,
    document_id: str,
    *,
    client=None,
) -> CoexistenceOutcome:
    """What is in force for this pair: creation authorised, creation refused, or no decision.

    It reads the pair's rows and hands them to the rule. A malformed history raises the rule's
    own refusal — it is never resolved into an answer here. An absent store raises
    `COEXISTENCE_REFUSED_STORE_UNAVAILABLE` rather than answering `COEXISTENCE_NO_DECISION`.
    """
    return effective_decision(
        decisions_for_pair(project_id, legacy_instance_id, document_id, client=client),
        project_id=project_id,
        legacy_instance_id=legacy_instance_id,
        document_id=document_id,
    )


# ======================================================================================
# Writing one decision.
# ======================================================================================
def record_decision(
    project_id: str,
    *,
    legacy_instance_id: str,
    document_id: str,
    decision_kind: str,
    rationale: str,
    reviewer: str,
    supersedes_id: str | None = None,
    client=None,
) -> Mapping[str, Any]:
    """Record ONE decision, or carry back the database's own refusal.

    ONE `rpc(...)` call. The lock, the head read, the supersession validation and the insert
    are the function's, in the function's one transaction — issuing them here as separate
    requests would release the lock at the end of its own statement and serialise nothing.

    `reviewer` is the authenticated identity the CALLER established from the verified token.
    It is never read from a request body, and this module does not derive one: a reviewer
    taken from caller data would put an unauthenticated name into the record of who decided.

    A correction names the decision it supersedes in `supersedes_id`. The database refuses a
    second initial decision for the pair, a supersession of anything but the current head, and
    a supersession of a decision that has already been superseded.
    """
    params = {
        "p_project_id": _text(project_id, "project_id"),
        "p_legacy_instance_id": _text(legacy_instance_id, "legacy_instance_id"),
        "p_document_id": _text(document_id, "document_id"),
        "p_decision_kind": _text(decision_kind, "decision_kind"),
        "p_rationale": _text(rationale, "rationale"),
        "p_reviewer": _text(reviewer, "reviewer"),
    }
    if decision_kind not in DECISION_KINDS:
        raise ValueError(
            f"decision_kind must be one of {list(DECISION_KINDS)} (got {decision_kind!r})."
        )
    if supersedes_id is not None:
        params["p_supersedes_id"] = _text(supersedes_id, "supersedes_id")

    try:
        response = _client(client).rpc(RECORD_FUNCTION, params).execute()
    except Exception as error:  # noqa: BLE001 — every branch below names what it caught
        refusal = _refusal_from(error)
        if refusal is None:
            raise
        raise refusal from error

    rows = _rows(response)
    if not rows:
        raise RuntimeError(
            "the coexistence decision function returned no row; a write that reports neither "
            "a row nor a refusal is not one this module can describe."
        )
    return rows[0]
