"""STAGE 7V — THE REVIEW INSTANCE IDENTITY, AND THE RULE THAT RESOLVES ONE.

WHY THIS MODULE EXISTS
======================
A review chain is keyed `(project_id, review_revision)`. Two different evidence pictures of
one project therefore both want `review_revision = 0`, and the key cannot tell them apart.
K1A put a registry of review pictures beside the chain, and a later step gave the three
recorded-review tables a nullable instance column, but **nothing in this application has ever
named an instance**: `grep -rn review_instance_id app/` returned nothing before this stage.
So the registry exists and the chain does not use it.

This module is the missing half, and it is deliberately PURE. It reads nothing, writes
nothing and imports no client. Given the instances a project already has, the revisions it
has already recorded, and the document a caller named, it answers one of exactly four things:

    REUSE           this project already has the instance for this document
    CREATE          this document needs an instance of its own
    PROJECT_SCOPED  no instance is named and the project has none: the call is the call
                    every existing caller makes, and the store resolves it as it always has
    (refused)       the answer is not stated by anything recorded, and is NOT chosen here

THE IDENTITIES, STATED ONCE
===========================
    review instance   (project_id, selected_document_id)
    review revision   (project_id, review_instance_id, review_revision)

The instance is the project's OWN picture of its evidence for ONE of its source documents.
A revision is a revision OF ONE INSTANCE. That is the whole of the model.

WHAT THIS MODULE WILL NOT DO
============================
It never assigns a document to an instance whose own picture is unstated. K1A's backfill left
`selected_document_id` NULL on every historical instance, deliberately: those chains were
recorded before a document was part of the key, and no evidence states which document each
one was about. Stamping the project's currently-selected document onto one of them would
assert a relationship the row's own evidence does not establish — and creating a second
instance for a document that one of those chains might already be would split one review into
two silent chains. Neither is chosen here. The refusal says so, and the remedy is an
operator's explicit act rather than this function's guess.

It never folds two documents into one instance, never orders instances by recency, and never
picks "the first" or "the latest" of anything. Where more than one instance could be meant
and nothing states which, the answer is a refusal.

It decides no engineering question, resolves no exception, advances no revision and sets no
gate. It answers which picture a request is about, and nothing else.
"""
from __future__ import annotations

import dataclasses
from collections.abc import Iterable, Mapping, Sequence
from typing import Any

__all__ = [
    "INSTANCE_OUTCOME_CREATE",
    "INSTANCE_OUTCOME_PROJECT_SCOPED",
    "INSTANCE_OUTCOME_REUSE",
    "INSTANCE_OUTCOMES",
    "REVIEW_INSTANCE_REFUSALS",
    "REVIEW_INSTANCE_REFUSED_AMBIGUOUS_DOCUMENT",
    "REVIEW_INSTANCE_REFUSED_AMBIGUOUS_LEGACY",
    "REVIEW_INSTANCE_REFUSED_DOCUMENT_ALREADY_HAS_INSTANCE",
    "REVIEW_INSTANCE_REFUSED_NOT_THE_LEGACY_CHAIN",
    "REVIEW_INSTANCE_REFUSED_AMBIGUOUS_PROJECT",
    "REVIEW_INSTANCE_REFUSED_CHAIN_WITHOUT_INSTANCE",
    "REVIEW_INSTANCE_REFUSED_CREATE_NOT_PERMITTED",
    "REVIEW_INSTANCE_REFUSED_DOCUMENT_UNKNOWN",
    "REVIEW_INSTANCE_REFUSED_STORE_UNAVAILABLE",
    "REVIEW_INSTANCE_REFUSED_UNSTATED_PICTURE",
    "InstanceResolution",
    "ReviewInstance",
    "ReviewInstanceRefused",
    "instance_from_row",
    "instances_from_rows",
    "legacy_instance_for_project",
    "resolve_review_instance",
    "review_identity",
    "review_revision_identity",
]

# ---------------------------------------------------------------- the outcomes
#: The project already holds the instance this document is reviewed from. Reopening a document
#: is this outcome, which is what makes reopening idempotent rather than additive.
INSTANCE_OUTCOME_REUSE = "INSTANCE_OUTCOME_REUSE"

#: The named document has no instance yet, and nothing recorded says it should not have one.
#: The caller may create it; this module creates nothing itself.
INSTANCE_OUTCOME_CREATE = "INSTANCE_OUTCOME_CREATE"

#: No document was named and the project has no instance at all. This is the call shape every
#: caller made before this stage existed, and it is answered by saying so rather than by
#: inventing an instance: the store's own writer resolves it exactly as it did before. It does
#: not depend on whether a chain already exists — a project whose chain exists is already open,
#: and the head read says so.
INSTANCE_OUTCOME_PROJECT_SCOPED = "INSTANCE_OUTCOME_PROJECT_SCOPED"

INSTANCE_OUTCOMES = (
    INSTANCE_OUTCOME_REUSE,
    INSTANCE_OUTCOME_CREATE,
    INSTANCE_OUTCOME_PROJECT_SCOPED,
)

# ---------------------------------------------------------------- the refusals
#: The registry could not be read at all — the migration that creates it has not been applied
#: to this deployment. Distinct from "the project has no instances", which is a fact about the
#: project: this is a fact about the deployment, and nothing was asked of the data.
REVIEW_INSTANCE_REFUSED_STORE_UNAVAILABLE = "REVIEW_INSTANCE_REFUSED_STORE_UNAVAILABLE"

#: The document named is not nameable — blank, or not a string. A caller who has not chosen is
#: not one this module may choose for.
REVIEW_INSTANCE_REFUSED_DOCUMENT_UNKNOWN = "REVIEW_INSTANCE_REFUSED_DOCUMENT_UNKNOWN"

#: The project has recorded review revisions and no instance. Which picture those revisions
#: belong to was never stated, and it is not stated after the fact — not by this module, and
#: not by the store's writer either, which refuses the same state independently.
REVIEW_INSTANCE_REFUSED_CHAIN_WITHOUT_INSTANCE = "REVIEW_INSTANCE_REFUSED_CHAIN_WITHOUT_INSTANCE"

#: Two or more instances, and no document named. Which picture is meant is not stated by the
#: call, and this module does not order instances by recency or pick one.
REVIEW_INSTANCE_REFUSED_AMBIGUOUS_PROJECT = "REVIEW_INSTANCE_REFUSED_AMBIGUOUS_PROJECT"

#: A document was named and an instance exists whose own document is UNSTATED. Whether that
#: instance is this document's picture is exactly what its row does not say, so it is neither
#: claimed for this document nor duplicated. See the module docstring.
REVIEW_INSTANCE_REFUSED_UNSTATED_PICTURE = "REVIEW_INSTANCE_REFUSED_UNSTATED_PICTURE"

#: Two or more instances name the same document. The registry's own unique key forbids it, so
#: this can only be reached against a deployment where that key is absent — and the answer is
#: still not a choice among them.
REVIEW_INSTANCE_REFUSED_AMBIGUOUS_DOCUMENT = "REVIEW_INSTANCE_REFUSED_AMBIGUOUS_DOCUMENT"

#: A create was asked for on a path that may not create. Fail-closed rather than a no-op: a
#: caller that asked for an instance it did not get must be told, not handed a same-shaped
#: answer with nothing behind it.
REVIEW_INSTANCE_REFUSED_CREATE_NOT_PERMITTED = "REVIEW_INSTANCE_REFUSED_CREATE_NOT_PERMITTED"

#: The project holds TWO OR MORE instances whose document is unstated, so which of them is its
#: legacy chain is not stated by any of their rows.
#:
#: TOLD APART FROM `REVIEW_INSTANCE_REFUSED_AMBIGUOUS_PROJECT` DELIBERATELY. That code answers a
#: statement about the CALL — an unnamed request to a project holding several pictures. This one
#: answers a statement about the DATA — a project whose unstated rows do not say which of them is
#: the chain recorded before a document was part of the identity. Both refuse rather than choose,
#: and a caller that branches on the code needs to tell them apart: the first is answered by
#: naming a document, the second is not. `legacy_instance_for_project` raises this one.
#:
#: Nothing prevents the state: the registry's partial unique index is
#: `where selected_document_id is not null`, so it deliberately does not cover these rows.
REVIEW_INSTANCE_REFUSED_AMBIGUOUS_LEGACY = "REVIEW_INSTANCE_REFUSED_AMBIGUOUS_LEGACY"

#: Stage 8J. A caller named a legacy instance that is NOT the one this project's registry
#: states is its legacy chain. TOLD APART FROM `AMBIGUOUS_LEGACY` deliberately: that code says
#: the registry does not name one, and this one says it does — and the caller named another.
#: Neither is a substitution: the eligible instance is the registry's to state, not the
#: request's to choose.
REVIEW_INSTANCE_REFUSED_NOT_THE_LEGACY_CHAIN = "REVIEW_INSTANCE_REFUSED_NOT_THE_LEGACY_CHAIN"

#: Stage 8J. The document already has a review instance OF ITS OWN, so a coexistence decision
#: about it can no longer affect opening: the question it answers has been settled. Refused
#: rather than recorded, because a decision that changes nothing would read as one that did.
REVIEW_INSTANCE_REFUSED_DOCUMENT_ALREADY_HAS_INSTANCE = (
    "REVIEW_INSTANCE_REFUSED_DOCUMENT_ALREADY_HAS_INSTANCE"
)

REVIEW_INSTANCE_REFUSALS = (
    REVIEW_INSTANCE_REFUSED_STORE_UNAVAILABLE,
    REVIEW_INSTANCE_REFUSED_DOCUMENT_UNKNOWN,
    REVIEW_INSTANCE_REFUSED_CHAIN_WITHOUT_INSTANCE,
    REVIEW_INSTANCE_REFUSED_AMBIGUOUS_PROJECT,
    REVIEW_INSTANCE_REFUSED_UNSTATED_PICTURE,
    REVIEW_INSTANCE_REFUSED_AMBIGUOUS_DOCUMENT,
    REVIEW_INSTANCE_REFUSED_CREATE_NOT_PERMITTED,
    REVIEW_INSTANCE_REFUSED_AMBIGUOUS_LEGACY,
    REVIEW_INSTANCE_REFUSED_NOT_THE_LEGACY_CHAIN,
    REVIEW_INSTANCE_REFUSED_DOCUMENT_ALREADY_HAS_INSTANCE,
)


class ReviewInstanceRefused(ValueError):
    """An instance this project's own state does not answer, refused rather than guessed.

    `code` is one of `REVIEW_INSTANCE_REFUSALS` and is the whole of the machine-readable
    answer; `statement` says which state was met and why it settles nothing. Nothing was
    written, created or advanced when this is raised.
    """

    def __init__(self, code: str, statement: str) -> None:
        super().__init__(f"{code}: {statement}")
        self.code = code
        self.statement = statement


def _text(value: Any, name: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{name} must be a non-empty string (got {value!r}).")
    return value


def _document_id(value: Any) -> str | None:
    """The named document, or None when the caller named none.

    None and a blank string are NOT the same statement and are not collapsed: None is a caller
    that did not choose, which is the ordinary request; a blank string is a caller that tried
    to choose and produced nothing, which is refused.
    """
    if value is None:
        return None
    if not isinstance(value, str) or not value.strip():
        raise ReviewInstanceRefused(
            REVIEW_INSTANCE_REFUSED_DOCUMENT_UNKNOWN,
            f"the document is named as {value!r}; a document is named by a non-empty string or "
            "not at all, and this module does not choose one",
        )
    return value


# ======================================================================================
# The record.
# ======================================================================================
@dataclasses.dataclass(frozen=True)
class ReviewInstance:
    """One registered review picture, exactly as the registry holds it.

    `selected_document_id` is `None` for every instance K1A backfilled, and that is a FACT
    rather than a missing value: those chains were recorded before a document was part of the
    identity, and the row states that no document was ever selected for them. Nothing here
    fills it in.

    `evidence_run_ids` is the run provenance COPIED from the revision the instance was derived
    from. It is provenance and not identity — K1A records that three live projects share one
    evidence digest across three different run ids — so it is carried verbatim as an opaque
    sequence and is never compared, ordered, deduplicated or made unique.
    """

    instance_id: str
    project_id: str
    evidence_run_ids: tuple[Any, ...] = ()
    selected_document_id: str | None = None
    created_at: Any = None

    @property
    def picture_is_stated(self) -> bool:
        """Whether this instance's own row says which document it is about."""
        return self.selected_document_id is not None

    @property
    def identity(self) -> tuple[str, str | None]:
        """`(project_id, selected_document_id)` — the instance's own identity."""
        return (self.project_id, self.selected_document_id)


def instance_from_row(row: Mapping[str, Any]) -> ReviewInstance:
    """One registry row as a record. A row this cannot describe is REFUSED, never filled in.

    The refusal is `ValueError` rather than `ReviewInstanceRefused`: a stored row this module
    cannot decode is a fault about the store's shape, not a state of the project that a caller
    could act on.
    """
    if not isinstance(row, Mapping):
        raise ValueError(f"a review instance row is {type(row).__name__} rather than a mapping.")
    instance_id = row.get("id")
    if not isinstance(instance_id, str) or not instance_id.strip():
        raise ValueError(
            f"a review instance row carries no usable id (got {instance_id!r}); an instance "
            "without its own identity cannot be named by a revision."
        )
    project_id = row.get("project_id")
    if not isinstance(project_id, str) or not project_id.strip():
        raise ValueError(
            f"review instance {instance_id} carries no usable project_id (got {project_id!r})."
        )
    document_id = row.get("selected_document_id")
    if document_id is not None and (not isinstance(document_id, str) or not document_id.strip()):
        raise ValueError(
            f"review instance {instance_id} carries a selected_document_id of "
            f"{document_id!r}, which is neither a document nor an explicit absence."
        )
    runs = row.get("evidence_run_ids")
    if runs is None:
        carried: tuple[Any, ...] = ()
    elif isinstance(runs, (list, tuple)):
        carried = tuple(runs)
    else:
        raise ValueError(
            f"review instance {instance_id} carries evidence_run_ids as "
            f"{type(runs).__name__} rather than a sequence; provenance is carried verbatim "
            "or not at all."
        )
    return ReviewInstance(
        instance_id=instance_id,
        project_id=project_id,
        evidence_run_ids=carried,
        selected_document_id=document_id,
        created_at=row.get("created_at"),
    )


def instances_from_rows(rows: Iterable[Mapping[str, Any]]) -> tuple[ReviewInstance, ...]:
    """Every registry row as a record, in the order given. One undecodable row refuses all."""
    return tuple(instance_from_row(row) for row in rows)


# ======================================================================================
# The identities.
# ======================================================================================
def review_identity(project_id: str, document_id: str | None) -> tuple[str, str | None]:
    """`(project_id, selected_document_id)` — the key a review INSTANCE is stated by."""
    return (_text(project_id, "project_id"), document_id)


def review_revision_identity(
    project_id: str, review_instance_id: str, review_revision: int
) -> tuple[str, str, int]:
    """`(project_id, review_instance_id, review_revision)` — the key a revision is stated by."""
    if not isinstance(review_revision, int) or isinstance(review_revision, bool):
        raise TypeError("review_revision must be an int.")
    return (
        _text(project_id, "project_id"),
        _text(review_instance_id, "review_instance_id"),
        review_revision,
    )


# ======================================================================================
# The resolution.
# ======================================================================================
@dataclasses.dataclass(frozen=True)
class InstanceResolution:
    """What this project's recorded state says the request is about.

    `instance` is set for `REUSE` and is `None` for the other two outcomes, which cannot name
    one: `CREATE` names a record that does not exist yet, and `PROJECT_SCOPED` names none.
    """

    outcome: str
    project_id: str
    document_id: str | None
    instance: ReviewInstance | None = None

    def __post_init__(self) -> None:
        if self.outcome not in INSTANCE_OUTCOMES:
            raise ValueError(
                f"outcome must be one of {list(INSTANCE_OUTCOMES)} (got {self.outcome!r})."
            )
        if (self.outcome == INSTANCE_OUTCOME_REUSE) != (self.instance is not None):
            raise ValueError(
                f"a {self.outcome} resolution carries "
                f"{'an instance' if self.instance is not None else 'no instance'}; only a "
                "reuse names one."
            )

    @property
    def review_instance_id(self) -> str | None:
        """The instance this resolution names, or None when it names none."""
        return self.instance.instance_id if self.instance is not None else None

    @property
    def identity(self) -> tuple[str, str | None]:
        """The instance identity this resolution answers with.

        For `CREATE` it is the identity the instance WOULD have — the project and the document
        — because that is the key the new row will carry. It is not a claim that the row
        exists.
        """
        if self.instance is not None:
            return self.instance.identity
        return (self.project_id, self.document_id)


def resolve_review_instance(
    instances: Sequence[ReviewInstance],
    *,
    project_id: str,
    document_id: Any = None,
    recorded_revisions: Sequence[int] = (),
    may_create: bool = True,
) -> InstanceResolution:
    """Which review instance this request is about, from the project's OWN recorded state.

    `instances` are the project's registered instances (any order — this function does not
    order them, and does not read recency). `recorded_revisions` are the revisions the project
    has already recorded; they are read ONLY to tell "a project with no review yet" apart from
    "a chain that was recorded before instances existed", which is a distinction the instance
    count alone cannot make.

    Pure: reads nothing, writes nothing, calls nothing. `may_create=False` states that the
    caller's path may not bring an instance into existence, so a document that would need one
    is refused rather than silently answered as a project-scoped call.

    Raises
    ------
    ReviewInstanceRefused
        The state met does not state which picture is meant. See `REVIEW_INSTANCE_REFUSALS`.
    """
    project = _text(project_id, "project_id")
    named = _document_id(document_id)
    for instance in instances:
        if not isinstance(instance, ReviewInstance):
            raise TypeError(
                f"instances must hold ReviewInstance records (got {type(instance).__name__}); "
                "a registry row this module cannot decode is not one it will reason over."
            )
    held = tuple(instances)
    revisions = tuple(recorded_revisions)

    # ==================================================================================
    # AN UNNAMED CALL. No document was named, so the question is the PROJECT's own: which
    # review is this project's review?
    #
    # It is answered from the instance count ALONE, and an instance whose picture is
    # UNSTATED is not an obstacle here. Stage 7V's first cut refused this case, and that was
    # wrong in a way worth stating: every project whose chain was recorded before a document
    # was part of the identity holds exactly one instance whose document is NULL, and
    # `POST /open` with no body is the call the deployed application makes for it. Refusing
    # meant taking the opening route down for a project that is simply already open. An
    # unnamed call has never asked "which document"; it has always asked "is this project's
    # review open", and one instance answers that whatever its picture says.
    #
    # What is STILL refused is the unnamed call to a project holding TWO pictures: there the
    # count alone does not answer, and nothing else states which is meant.
    # ==================================================================================
    if named is None:
        if not held:
            # No instance at all. This is the call every caller made before instances
            # existed, and its answer does not depend on whether a chain is recorded: the
            # chain is project-scoped either way, the caller's own head read reports the
            # revision that is recorded (or none), and nothing is created here. A project
            # whose chain exists is simply already open.
            return InstanceResolution(
                outcome=INSTANCE_OUTCOME_PROJECT_SCOPED,
                project_id=project,
                document_id=None,
            )
        if len(held) == 1:
            return InstanceResolution(
                outcome=INSTANCE_OUTCOME_REUSE,
                project_id=project,
                document_id=None,
                instance=held[0],
            )
        raise ReviewInstanceRefused(
            REVIEW_INSTANCE_REFUSED_AMBIGUOUS_PROJECT,
            f"project {project} holds {len(held)} review instances and this call names no "
            "document. Which evidence picture it is about is not stated by the call, and it is "
            "not chosen here",
        )

    # ==================================================================================
    # A DOCUMENT WAS NAMED. Which picture is meant is now a question the registry can
    # answer, and the one state it must never answer by choosing is an instance whose own
    # row does not say which document it is.
    # ==================================================================================
    matching = tuple(i for i in held if i.selected_document_id == named)
    if len(matching) > 1:
        raise ReviewInstanceRefused(
            REVIEW_INSTANCE_REFUSED_AMBIGUOUS_DOCUMENT,
            f"project {project} holds {len(matching)} review instances that all name document "
            f"{named}; nothing states which of them a revision of that document belongs to, "
            "and none is chosen here",
        )
    if matching:
        return InstanceResolution(
            outcome=INSTANCE_OUTCOME_REUSE,
            project_id=project,
            document_id=named,
            instance=matching[0],
        )

    unstaged = tuple(i for i in held if not i.picture_is_stated)
    if unstaged:
        raise ReviewInstanceRefused(
            REVIEW_INSTANCE_REFUSED_UNSTATED_PICTURE,
            f"project {project} holds {len(unstaged)} review instance(s) whose document is "
            f"unstated, and none of them names {named}. Whether one of those chains is this "
            "picture is exactly what its row does not say, so it is neither claimed for a "
            "document nor duplicated, and no second chain is started here",
        )

    if not held and revisions:
        # A document named against a chain whose picture was never stated, with no instance
        # to have stated it. Naming a document for those revisions asserts a relationship
        # their own evidence does not establish, and starting a second chain beside them
        # splits one review into two — so neither is done.
        raise ReviewInstanceRefused(
            REVIEW_INSTANCE_REFUSED_CHAIN_WITHOUT_INSTANCE,
            f"project {project} has recorded {len(revisions)} review revision(s) and no "
            f"review instance, so document {named} cannot be shown to be the picture those "
            "revisions belong to; it is neither claimed for them nor given a second chain "
            "beside them",
        )

    # Every instance states a picture and none is this document, or there are none at all:
    # the named document has no review yet, and nothing recorded says it should not have one.
    if not may_create:
        raise ReviewInstanceRefused(
            REVIEW_INSTANCE_REFUSED_CREATE_NOT_PERMITTED,
            f"document {named} has no review instance in project {project}, and this path may "
            "not create one; a review of it cannot be addressed from here",
        )
    return InstanceResolution(
        outcome=INSTANCE_OUTCOME_CREATE, project_id=project, document_id=named
    )


def legacy_instance_for_project(
    instances: Sequence[ReviewInstance],
) -> ReviewInstance | None:
    """This project's legacy chain — the ONE instance whose own row states no document.

    A chain recorded before a document was part of the identity holds one instance whose
    `selected_document_id` is NULL, and that row is the whole of what the registry says about
    it. This answers WHICH instance that is, so that a caller can address it. It does NOT
    answer what that chain historically represented: no row states that, and nothing here
    infers, fills in or revisits it.

    Pure: it takes the project's instances and nothing else. It does not order them, sort
    them, read recency or compare `created_at`, and an empty unstated set is `None` — the
    honest "this project has no legacy chain" — never a stated instance standing in for one.

    Raises
    ------
    ReviewInstanceRefused
        The project holds TWO OR MORE instances whose picture is unstated. Which of them the
        legacy chain is is not stated by any of their rows, and none is chosen here.
    """
    for instance in instances:
        if not isinstance(instance, ReviewInstance):
            raise TypeError(
                f"instances must hold ReviewInstance records (got "
                f"{type(instance).__name__}); a registry row this module cannot decode is not "
                "one it will reason over."
            )
    unstaged = tuple(i for i in instances if not i.picture_is_stated)
    if not unstaged:
        return None
    if len(unstaged) > 1:
        # Sorted for a DETERMINISTIC message, not for a choice: the ids are named so a human
        # can repair the data, and no ordering decides which of them is the legacy chain.
        raise ReviewInstanceRefused(
            REVIEW_INSTANCE_REFUSED_AMBIGUOUS_LEGACY,
            f"the project holds {len(unstaged)} review instances whose document is unstated "
            f"({sorted(i.instance_id for i in unstaged)}); which of them is its legacy chain "
            "is not stated by any of their rows, and none is chosen here",
        )
    return unstaged[0]
