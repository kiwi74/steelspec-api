"""STAGE 8H — THE LEGACY INSTANCE RESOLVER, AND WHAT IT REFUSES TO GUESS.

WHAT THIS FILE IS FOR
=====================
Stage 8F and 8G established the shape of the problem. A review chain recorded before a document
was part of the identity holds an instance whose `selected_document_id` is NULL — K1A's backfill
wrote one per project, K2's writer creates one for a genuinely empty chain, and the application
never creates one for a named document. That row is the "legacy chain" a coexistence decision
has to be addressed to, and until now nothing returned it: the identity rule computes the
unstated set only in order to REFUSE the case, and the refusal carries a count rather than the
instance.

`legacy_instance_for_project` answers which instance it is. This file pins the four states it can
meet and — more importantly — the two it must never resolve: a project with several unstated
instances, and a project with none. Neither is filled in, ordered or guessed at.

PURE, AND PROVEN SO HERE
========================
The resolver is domain-only: it takes instances and returns one, or None, or refuses. This file
imports the domain module and nothing else, and asserts statically that the resolver's own source
names no client, no environment variable and no network module — so it cannot acquire a database
dependency without this failing first.
"""
from __future__ import annotations

import inspect
import re

import pytest

from app.cad_engine.review_instance_identity import (
    REVIEW_INSTANCE_REFUSED_AMBIGUOUS_LEGACY,
    REVIEW_INSTANCE_REFUSED_AMBIGUOUS_PROJECT,
    REVIEW_INSTANCE_REFUSED_DOCUMENT_ALREADY_HAS_INSTANCE,
    REVIEW_INSTANCE_REFUSED_NOT_THE_LEGACY_CHAIN,
    REVIEW_INSTANCE_REFUSED_STORE_UNAVAILABLE,
    REVIEW_INSTANCE_REFUSED_UNSTATED_PICTURE,
    REVIEW_INSTANCE_REFUSALS,
    ReviewInstance,
    ReviewInstanceRefused,
    legacy_instance_for_project,
)

PROJECT = "00000000-0000-4000-8000-000000000001"
OTHER_PROJECT = "00000000-0000-4000-8000-000000000002"
LEGACY = "00000000-0000-4000-8000-0000000000e1"
DOCUMENT = "00000000-0000-4000-8000-0000000000d1"


def _legacy(instance_id: str = LEGACY, project_id: str = PROJECT) -> ReviewInstance:
    """One historical instance: its own row states no document."""
    return ReviewInstance(instance_id=instance_id, project_id=project_id)


def _stated(instance_id: str, document_id: str = DOCUMENT,
            project_id: str = PROJECT) -> ReviewInstance:
    return ReviewInstance(
        instance_id=instance_id, project_id=project_id, selected_document_id=document_id
    )


# ======================================================================================
# THE FOUR STATES.
# ======================================================================================
def test_no_unstated_instance_is_none_and_not_a_stated_one_standing_in():
    """A project whose instances all state their document has no legacy chain.

    `None` is the answer, and it is deliberately NOT the first stated instance: a chain that
    says which document it is about is not the chain that says nothing, and offering one as a
    stand-in is exactly the substitution this module refuses everywhere else.
    """
    instances = (_stated("i-1"), _stated("i-2", document_id="00000000-0000-4000-8000-0000000000d2"))
    assert legacy_instance_for_project(instances) is None
    assert legacy_instance_for_project(()) is None


def test_exactly_one_unstated_instance_is_returned():
    """The ordinary historical case, and the whole point of the resolver."""
    legacy = _legacy()
    assert legacy_instance_for_project((legacy,)) is legacy


def test_the_stated_instances_around_it_are_ignored():
    """The legacy chain is found among a project's other pictures, not instead of them."""
    legacy = _legacy()
    instances = (_stated("i-1"), legacy, _stated("i-2", document_id="00000000-0000-4000-8000-0000000000d2"))
    assert legacy_instance_for_project(instances) is legacy


def test_two_unstated_instances_are_refused_rather_than_chosen():
    """THE STATE THE RESOLVER EXISTS TO REFUSE.

    Nothing in either row states which of them is the legacy chain, and the schema does not
    prevent a project from holding two: the only partial unique index on the table excludes the
    unstated rows by construction. So the answer is a refusal, and no ordering, age or recency
    is consulted to break the tie.
    """
    first, second = _legacy("i-a"), _legacy("i-b")
    with pytest.raises(ReviewInstanceRefused) as caught:
        legacy_instance_for_project((first, second))
    refusal = caught.value
    assert refusal.code == REVIEW_INSTANCE_REFUSED_AMBIGUOUS_LEGACY
    assert "i-a" in refusal.statement and "i-b" in refusal.statement, (
        "the refusal names neither candidate, so a human cannot repair the data from it"
    )


def test_the_legacy_ambiguity_is_told_apart_from_the_project_ambiguity():
    """The two refusals answer DIFFERENT questions, so a caller branching on the code can act.

    `REVIEW_INSTANCE_REFUSED_AMBIGUOUS_PROJECT` answers a statement about the CALL — an unnamed
    request to a project holding several pictures — and it is answered by naming a document.
    `REVIEW_INSTANCE_REFUSED_AMBIGUOUS_LEGACY` answers a statement about the DATA — a project
    whose unstated rows do not say which is the chain recorded before a document was part of the
    identity — and naming a document does not answer it. Reusing one code for both would leave a
    caller unable to tell which repair it is being asked for.
    """
    assert REVIEW_INSTANCE_REFUSED_AMBIGUOUS_LEGACY != "REVIEW_INSTANCE_REFUSED_AMBIGUOUS_PROJECT"
    assert REVIEW_INSTANCE_REFUSED_AMBIGUOUS_LEGACY in REVIEW_INSTANCE_REFUSALS, (
        "the code must be a member of the closed vocabulary it is documented to belong to"
    )
    assert len(set(REVIEW_INSTANCE_REFUSALS)) == len(REVIEW_INSTANCE_REFUSALS), (
        "the closed vocabulary carries a duplicate"
    )


def test_the_order_of_the_instances_changes_nothing():
    """Purity against the one shortcut this module forbids: choosing by position.

    The same set in every order gives the same answer — and in the ambiguous case the same
    refusal — so nothing is being picked off the front of a list.
    """
    legacy, a, b = _legacy(), _stated("i-1"), _stated("i-2", document_id="00000000-0000-4000-8000-0000000000d2")
    assert legacy_instance_for_project((legacy, a, b)) is legacy
    assert legacy_instance_for_project((a, b, legacy)) is legacy
    assert legacy_instance_for_project((b, legacy, a)) is legacy

    first, second = _legacy("i-a"), _legacy("i-b")
    for order in ((first, second), (second, first)):
        with pytest.raises(ReviewInstanceRefused):
            legacy_instance_for_project(order)


def test_a_row_this_module_cannot_decode_is_a_type_error_not_a_choice():
    """The same stance `resolve_review_instance` takes: an undecodable row refuses all."""
    with pytest.raises(TypeError):
        legacy_instance_for_project(({"instance_id": LEGACY},))
    with pytest.raises(TypeError):
        legacy_instance_for_project(("not-an-instance",))


# ======================================================================================
# PURITY, ASSERTED RATHER THAN ASSUMED.
# ======================================================================================
def test_the_resolver_reaches_no_client_no_environment_and_no_network():
    """Read out of the source, so a future edit that reached for a database fails here first.

    The resolver is the one place where "which instance is the legacy chain" is decided, and it
    must be answerable from rows a caller already holds — never from a query, an environment
    variable or a socket.

    This scan is deliberately about DEPENDENCIES only. "It does not choose by recency" is
    asserted behaviourally, by permuting the input above, rather than by looking for the word —
    a token scan would trip on the docstring that disowns the shortcut.
    """
    source = inspect.getsource(legacy_instance_for_project)
    for forbidden in (
        "supabase", "os.environ", "getenv", "socket", "httpx", "requests", "connect(",
        "import ", "execute(", ".table(",
    ):
        assert forbidden not in source, forbidden


def test_the_module_it_lives_in_still_imports_nothing_that_could_open_a_connection():
    """The resolver is only as pure as the module around it."""
    import app.cad_engine.review_instance_identity as module

    imported = {
        line.split()[1].split(".")[0]
        for line in inspect.getsource(module).splitlines()
        if re.match(r"^(import|from)\s", line)
    }
    assert imported <= {"__future__", "dataclasses", "collections", "typing"}, sorted(imported)


# ======================================================================================
# STAGE 8J.4A — THE TWO CODES THE RECORDING SERVICE NEEDS, AND NOTHING ELSE.
# ======================================================================================
def test_the_two_recording_codes_are_members_of_the_closed_vocabulary():
    """Both are in the tuple the refusal class documents itself against, and neither
    duplicates an existing member."""
    assert REVIEW_INSTANCE_REFUSED_NOT_THE_LEGACY_CHAIN in REVIEW_INSTANCE_REFUSALS
    assert REVIEW_INSTANCE_REFUSED_DOCUMENT_ALREADY_HAS_INSTANCE in REVIEW_INSTANCE_REFUSALS
    assert len(set(REVIEW_INSTANCE_REFUSALS)) == len(REVIEW_INSTANCE_REFUSALS)
    assert len(REVIEW_INSTANCE_REFUSALS) == 10, len(REVIEW_INSTANCE_REFUSALS)


def test_they_are_exported_and_can_be_raised_through_the_existing_mechanism():
    """The SAME refusal type carries them — no second vocabulary, no new mechanism."""
    import app.cad_engine.review_instance_identity as module

    assert module.__all__.count(REVIEW_INSTANCE_REFUSED_NOT_THE_LEGACY_CHAIN) == 1
    assert module.__all__.count(REVIEW_INSTANCE_REFUSED_DOCUMENT_ALREADY_HAS_INSTANCE) == 1
    for code in (
        REVIEW_INSTANCE_REFUSED_NOT_THE_LEGACY_CHAIN,
        REVIEW_INSTANCE_REFUSED_DOCUMENT_ALREADY_HAS_INSTANCE,
    ):
        refused = ReviewInstanceRefused(code, "a stated reason")
        assert refused.code == code and refused.statement == "a stated reason"
        assert isinstance(refused, ValueError)


def test_the_existing_codes_mean_what_they_meant():
    """The two additions do not touch the codes already in the vocabulary — and the one
    Stage 8H.1 added still carries its own condition, not the new one."""
    assert REVIEW_INSTANCE_REFUSED_AMBIGUOUS_LEGACY in REVIEW_INSTANCE_REFUSALS
    for existing in (
        REVIEW_INSTANCE_REFUSED_AMBIGUOUS_PROJECT,
        REVIEW_INSTANCE_REFUSED_UNSTATED_PICTURE,
        REVIEW_INSTANCE_REFUSED_STORE_UNAVAILABLE,
    ):
        assert existing in REVIEW_INSTANCE_REFUSALS
    first, second = _legacy("i-a"), _legacy("i-b")
    with pytest.raises(ReviewInstanceRefused) as caught:
        legacy_instance_for_project((first, second))
    assert caught.value.code == REVIEW_INSTANCE_REFUSED_AMBIGUOUS_LEGACY, (
        "an ambiguous legacy identity no longer raises the code Stage 8H.1 added"
    )
