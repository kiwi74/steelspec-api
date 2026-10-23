"""STAGE 7V — THE STORE FOR REVIEW INSTANCES.

Three operations and nothing else:

    instances_for_project(project_id)                          READ
    resolve_for_document(project_id, document_id=...)          READ (the rule, applied)
    ensure_instance_for_document(project_id, document_id)      WRITE (at most one row)

THE RULE IS NOT RESTATED HERE. `resolve_review_instance` in
`app.cad_engine.review_instance_identity` owns which picture a request is about; this module
only supplies it with what the project holds and carries out what it answered. The one thing
this module adds is the database's own last word: a partial unique key on
`(project_id, selected_document_id)` refuses a second instance for one document, and a
refusal is read back as the winner rather than reported as a failure — which is what makes
"reopening the same document" idempotent even when two requests arrive at once.

NO OWNERSHIP COLUMN AND NO SECOND AUTHORIZATION PATH. An instance belongs to a project, and
which reviewer may open that project's review is decided by the request's own authorization
before this module is called. There is no argument here that could reach another project.

WHAT THIS MODULE REFUSES TO DO
==============================
It does not name a document for an instance whose own document is unstated, and it does not
create an instance for a document when the project holds one whose picture is unstated. Both
are `resolve_review_instance`'s refusals, propagating unchanged — this module performs no
resolution of its own and has no fallback that would paper over one.

The store's ABSENCE is a state of the deployment and is told apart from a fault: a deployment
where the registry's migration has not been applied raises
`REVIEW_INSTANCE_REFUSED_STORE_UNAVAILABLE` from every operation, so the caller learns that
nothing was asked of the data rather than reading an empty registry as "no instances".
"""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from app.cad_engine.review_instance_identity import (
    REVIEW_INSTANCE_REFUSED_AMBIGUOUS_DOCUMENT,
    REVIEW_INSTANCE_REFUSED_DOCUMENT_UNKNOWN,
    REVIEW_INSTANCE_REFUSED_STORE_UNAVAILABLE,
    InstanceResolution,
    ReviewInstance,
    ReviewInstanceRefused,
    instances_from_rows,
    resolve_review_instance,
)

__all__ = [
    "INSTANCE_TABLE",
    "REVIEW_INSTANCE_REFUSED_DOCUMENT_UNKNOWN",
    "REVIEW_INSTANCE_REFUSED_STORE_UNAVAILABLE",
    "ReviewInstanceRefused",
    "ensure_instance_for_document",
    "instances_for_project",
    "resolve_for_document",
]

#: The registry K1A created. It is named here, in the one module that reads and writes it, so
#: that "where is a review instance recorded" has one answer in the codebase.
INSTANCE_TABLE = "connection_review_instances"

_FOREIGN_KEY_VIOLATION = "23503"
_UNIQUE_VIOLATION = "23505"
#: The client's own code for "this table is not in the schema cache" — the refusal a deployment
#: without this table's migration gives.
_UNKNOWN_TABLE_CODE = "PGRST205"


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
    """Whether the client's refusal says the registry is not present AT ALL."""
    if getattr(error, "code", None) == _UNKNOWN_TABLE_CODE:
        return True
    described = _described(error).lower()
    return _UNKNOWN_TABLE_CODE in described or "schema cache" in described


def _absent() -> ReviewInstanceRefused:
    return ReviewInstanceRefused(
        REVIEW_INSTANCE_REFUSED_STORE_UNAVAILABLE,
        "the review instance registry is not present in this deployment (its migration has "
        "not been applied), so no project's review picture could be read or recorded. Nothing "
        "was asked of the data and nothing was written",
    )


# ======================================================================================
# Reading.
# ======================================================================================
def instances_for_project(project_id: str, *, client=None) -> tuple[ReviewInstance, ...]:
    """Every review instance this project has registered, decoded — or none when it has none.

    An empty tuple is the honest answer for a project with no review, and it is NOT the same
    statement as an absent store: that raises, because a registry which cannot be read has not
    said the project holds nothing.

    The rows are returned in the order the store gave them. Nothing is sorted by recency and
    nothing is chosen: ordering a set of evidence pictures by when they were created is the
    inference this stage exists to refuse.
    """
    project = _text(project_id, "project_id")
    try:
        response = (
            _client(client)
            .table(INSTANCE_TABLE)
            .select("*")
            .eq("project_id", project)
            .execute()
        )
    except Exception as error:  # noqa: BLE001 — the store's ABSENCE is a state, not a fault
        if _store_is_absent(error):
            raise _absent() from error
        raise
    return instances_from_rows(_rows(response))


def resolve_for_document(
    project_id: str,
    *,
    document_id: Any = None,
    recorded_revisions: Sequence[int] = (),
    may_create: bool = False,
    client=None,
) -> InstanceResolution:
    """Which review instance `(project_id, document_id)` is, from the project's own registry.

    `recorded_revisions` is passed through to the rule, which reads it only to tell a project
    with no review at all apart from a chain recorded before instances existed. It is the
    caller's own answer — this module does not read the review chain, so that the read of the
    chain keeps ONE owner.

    `may_create` defaults to False here, unlike the rule: reading a review and opening one are
    different acts, and a read path that could bring an instance into existence would be one.
    The opening path states `may_create=True` explicitly.
    """
    instances = instances_for_project(project_id, client=client)
    return resolve_review_instance(
        instances,
        project_id=project_id,
        document_id=document_id,
        recorded_revisions=recorded_revisions,
        may_create=may_create,
    )


# ======================================================================================
# Writing one instance.
# ======================================================================================
def ensure_instance_for_document(
    project_id: str,
    document_id: str,
    *,
    evidence_run_ids: Sequence[Any] = (),
    client=None,
) -> ReviewInstance:
    """The instance for this document, created if the project does not have it yet.

    Idempotent by the DATABASE's own key rather than by a read-then-write check: the registry's
    partial unique key on `(project_id, selected_document_id)` refuses a second row for one
    document, and that refusal is answered by reading back the row that won. Two concurrent
    opens of one document therefore converge on one instance instead of racing to create two,
    and a sequential re-open returns the same row unchanged.

    The insert names `project_id`, `selected_document_id` and `evidence_run_ids` and NOTHING
    else. The registry's remaining lineage columns — the drawing and the drawing set — are
    left absent, because this call knows a DOCUMENT and knows no drawing: a drawing is
    selected later, by a separate act, and never inferred here. Their absence is the same
    fact K1A recorded for every historical instance.

    Raises
    ------
    ReviewInstanceRefused
        The registry is absent, the document is not owned by this project (or does not exist),
        or the read-back after a unique refusal does not find exactly one row.
    """
    project = _text(project_id, "project_id")
    document = _text(document_id, "document_id")
    payload = {
        "project_id": project,
        "selected_document_id": document,
        # Sent as the JSON value the column holds, never as a string: the column is `json` and
        # a str would be stored as one run id called '["a","b"]'.
        "evidence_run_ids": list(evidence_run_ids),
    }
    try:
        response = _client(client).table(INSTANCE_TABLE).insert(payload).execute()
    except Exception as error:  # noqa: BLE001 — every branch below names what it caught
        if _store_is_absent(error):
            raise _absent() from error
        code = getattr(error, "code", None)
        if code == _UNIQUE_VIOLATION:
            # Another request recorded this document's instance first. Its row is the answer,
            # and it is read back rather than reconstructed from what this call sent.
            return _sole_instance_for_document(project, document, client=client)
        if code == _FOREIGN_KEY_VIOLATION:
            raise ReviewInstanceRefused(
                REVIEW_INSTANCE_REFUSED_DOCUMENT_UNKNOWN,
                f"document {document} is not a source document of project {project} (or one of "
                "the two does not exist), so no review instance was recorded for it "
                f"({_described(error)})",
            ) from error
        raise
    rows = _rows(response)
    if not rows:
        raise RuntimeError(
            "the review instance insert returned no row; a write that reports neither a row "
            "nor a refusal is not one this module can describe."
        )
    return instances_from_rows(rows)[0]


def _sole_instance_for_document(
    project_id: str, document_id: str, *, client=None
) -> ReviewInstance:
    """The one instance this project holds for this document, or a refusal saying why not.

    Called only after the database refused a second row for the pair, so a count other than one
    is a state this module cannot explain and does not paper over.
    """
    matching = tuple(
        instance
        for instance in instances_for_project(project_id, client=client)
        if instance.selected_document_id == document_id
    )
    if len(matching) != 1:
        raise ReviewInstanceRefused(
            REVIEW_INSTANCE_REFUSED_AMBIGUOUS_DOCUMENT,
            f"recording document {document_id}'s review instance in project {project_id} was "
            f"refused as already recorded, and reading the registry back found "
            f"{len(matching)} instance(s) naming it rather than one; which of them a revision "
            "belongs to is not stated by anything, and none is chosen here",
        )
    return matching[0]
