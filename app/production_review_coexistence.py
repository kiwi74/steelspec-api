"""STAGE 8J — RECORDING A COEXISTENCE DECISION, BY AN AUTHENTICATED REVIEWER.

THE ONE WRITE THIS MILESTONE ADDS
=================================
A coexistence decision says whether a document's review may exist BESIDE the legacy chain its
project already recorded. Only a human may say it, and this module is the only place the
application asks one to.

WHAT IT DECIDES, AND WHAT IT LEAVES TO THE DATABASE
===================================================
It reads the project's instances ONCE and answers two questions about the request:

  * is the legacy instance the caller named THE eligible one — the project's single
    unstated-picture instance, resolved by the identity rule and by nothing else?
  * does the target document already have a review instance OF ITS OWN, in which case the
    question this decision answers has been settled by opening and the decision is refused
    rather than recorded as one that changed something?

It does NOT check that the document belongs to the project. The database's own guard is
authoritative for document existence and project membership, and it already says so with its own
codes; a second check here could only disagree with it.

It does NOT decide whether the decision is legal against the history already recorded. That is
the database's, in one transaction under its advisory lock — duplicate initial decisions,
supersession validity and current-head are all its rules, and its refusal codes are carried back
unchanged. Re-stating them here would be re-implementing concurrency-sensitive logic outside the
transaction that makes it true.

REVIEWER IDENTITY
=================
It is a PARAMETER, supplied by the authenticated server-side caller from the verified access
token. This module never reads one from request data, and it has no body to read one from.
"""
from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from app.cad_engine.review_instance_identity import (
    REVIEW_INSTANCE_REFUSED_DOCUMENT_ALREADY_HAS_INSTANCE,
    REVIEW_INSTANCE_REFUSED_NOT_THE_LEGACY_CHAIN,
    ReviewInstanceRefused,
    legacy_instance_for_project,
)
from app.engineering_data import review_instance_coexistence_repository as coexistence
from app.engineering_data import review_instance_repository as registry

__all__ = ["record_reviewer_coexistence_decision"]


def record_reviewer_coexistence_decision(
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
    """Record ONE authenticated reviewer's coexistence decision, or refuse it.

    The instance registry is read ONCE and the same tuple answers both instance checks, so the
    two cannot disagree about what the project holds.

    Raises
    ------
    ReviewInstanceRefused
        No eligible legacy chain, an ambiguous one, one that is not the instance named, a
        document that already has its own instance, or a registry that cannot be read.
    CoexistenceRefused
        The database's own refusal, propagating unchanged from the write path.
    """
    held = registry.instances_for_project(project_id)

    # (1) THE LEGACY CHAIN, by the only rule that may name it. An ambiguous project refuses
    # HERE, inside the resolver, and is not caught: its code is the resolver's own.
    eligible = legacy_instance_for_project(held)

    # (2) THE INSTANCE NAMED MUST BE THAT ONE. No substitution, and no acceptance of an
    # instance that merely belongs to the project: which instance is the legacy chain is the
    # registry's to state, not the request's to choose.
    if eligible is None or eligible.instance_id != legacy_instance_id:
        raise ReviewInstanceRefused(
            REVIEW_INSTANCE_REFUSED_NOT_THE_LEGACY_CHAIN,
            f"instance {legacy_instance_id} is not project {project_id}'s eligible legacy "
            "chain, so a decision about that pair would be addressed to a chain the registry "
            "does not state. Nothing was recorded",
        )

    # (3) THE DOCUMENT IS NOT ALREADY THE SUBJECT OF ITS OWN REVIEW. A decision that can no
    # longer affect opening would read as one that did.
    if any(instance.selected_document_id == document_id for instance in held):
        raise ReviewInstanceRefused(
            REVIEW_INSTANCE_REFUSED_DOCUMENT_ALREADY_HAS_INSTANCE,
            f"document {document_id} already has a review instance of its own, so a "
            "coexistence decision about it can no longer affect opening. Nothing was recorded",
        )

    # (4) THE DATABASE'S WRITE PATH, and nothing else decides the history rules.
    return coexistence.record_decision(
        project_id,
        legacy_instance_id=legacy_instance_id,
        document_id=document_id,
        decision_kind=decision_kind,
        rationale=rationale,
        reviewer=reviewer,
        supersedes_id=supersedes_id,
        client=client,
    )
