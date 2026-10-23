"""STAGE 7H — REVIEWED MEMBER LENGTHS, READ FROM THE RECORDED REVIEW STATE.

The fabrication member schedule prints the member row's own `steel_members.length_mm` — the
EXTRACTED length — and keeps doing so. A human reviewer may ALSO supply a length for a member
through the MVP member-review answer (`ANSWER_MEMBER_REVIEW_VALUES`), and that value is
recorded, never written back: it lives in the review store's recorded task answer, and the
automation seam overlays it onto a COPY of the member row in memory, immediately before 7A
(`_with_reviewed_member_values`) — `steel_members.length_mm` is never touched. This module is
the READ half the report needs to show the reviewed value ALONGSIDE the extracted one, in its
own column, without ever replacing it.

WHAT IT READS
=============
ONE existing project-scoped read: `read_connection_review_state(project_id)` — the project's
CURRENT recorded revision and its items, assembled by J21/J22. Nothing here names a revision
(a stale revision is therefore never asked for), nothing writes to the review store, and no
second review reader is added:

  * the recorded answers are read through the EXISTING `resolutions_from_item`, the same
    replay reader the resumption path uses, so a partial or unreadable payload is refused
    rather than half-read; and
  * each answer is re-validated through the EXISTING `_validate_member_review_values` — the
    exact validator the writer used — so a value the review workflow would refuse is never
    displayed as a reviewed one.

The module imports that validator from its owner (`app.cad_engine.exception_resolution`)
rather than re-implementing it: reuse of the established resolution validation, not a
parallel copy of it.

IDENTITY, AND WHY A BARE MARK IS NOT ENOUGH
===========================================
A reviewed length is keyed by MEMBER MARK inside ONE connection's supplement, and a mark is
NOT globally unique across a project's connections. So every value is attributed to the review
PACKAGE that recorded it (and the recorded revision), and a mark whose reviewed value is
recorded by more than one package is AMBIGUOUS — the report is told so and chooses neither,
rather than letting one connection's value silently stand for a mark another connection also
owns.

FAIL-CLOSED
===========
The result is one of three honest states, per read and per member:

  * NOT REVIEWED — the project has recorded NO revision at all, or this mark has none in it;
  * AMBIGUOUS — this mark's reviewed value is recorded by more than one package;
  * STALE — the recorded review's evidence fingerprint no longer matches the project's current
    persisted evidence (`snapshot_is_stale`); every recorded value is suppressed, because the
    review was computed against evidence that has since changed;
  * UNAVAILABLE — the review state could not be read, a revision was recorded but its snapshot
    could not be reconstructed, a recorded member-review answer could not be re-validated, or
    the staleness comparison could not be completed. Every member then says so rather than a
    value the report cannot stand behind.

A missing snapshot is NEVER read as "nothing was recorded": whether a revision exists is asked of
the repository's own header read, so a recorded-but-unreadable state reads UNAVAILABLE, not NOT
REVIEWED. And an unverifiable staleness comparison is NEVER read as fresh: it reads UNAVAILABLE.

WHAT IT DOES NOT CLAIM
======================
A reviewed length is a HUMAN-SUPPLIED value whose provenance is `HUMAN_SUPPLEMENTED`. Nothing
here says it is verified, approved or technically correct — only that a reviewer supplied it,
and which recorded revision and package recorded it. No tolerance is invented and no reviewed
value is ever labelled as an extracted or an engineering-verified one.
"""
from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass

from app.cad_engine.connection_review_snapshot import evidence_identity, snapshot_is_stale
from app.cad_engine.exception_resolution import (
    ANSWER_MEMBER_REVIEW_VALUES,
    _validate_member_review_values,
)
from app.cad_engine.reviewed_connection_specification import PROVENANCE_HUMAN_SUPPLEMENTED
from app.engineering_data.connection_review_repository import (
    latest_recorded_revision,
    project_evidence_rows,
    read_connection_review_state,
)
from app.production_review.project_workflow_resumption import resolutions_from_item

__all__ = [
    "ReviewedMemberLength",
    "ReviewedLengthReport",
    "reviewed_lengths_for_project",
]


@dataclass(frozen=True)
class ReviewedMemberLength:
    """One member's reviewed length, attributed to the review package that recorded it.

    `provenance` is the review vocabulary's own HUMAN_SUPPLEMENTED label, carried so a caller
    cannot present the value without it. `review_revision` and `review_package_id` are the
    recorded address the value was read from — the report prints them beside the number.
    """

    mark: str
    length_mm: float
    review_package_id: str
    review_revision: int
    provenance: str = PROVENANCE_HUMAN_SUPPLEMENTED


@dataclass(frozen=True)
class ReviewedLengthReport:
    """What the project's recorded review state says about reviewed member lengths, or its absence.

    `available` is False only when the state could not be read or re-validated: the caller must
    then say so for every member rather than showing `Not reviewed`, because "we could not read
    a review" and "no review was recorded" are different facts. `by_mark` holds the unambiguous
    values; `ambiguous_marks` holds marks whose reviewed value more than one package recorded.
    """

    available: bool
    by_mark: Mapping[str, ReviewedMemberLength]
    ambiguous_marks: frozenset[str]
    review_revision: int | None
    #: STAGE 7I-D — TRUE when the recorded snapshot is POSITIVELY stale against the project's
    #: current persisted evidence (the existing fingerprint changed since the review was
    #: recorded). A caller MUST then suppress every value in `by_mark`: the entries are kept so
    #: a caller can see WHICH marks had a reviewed value, but none may be displayed. A stale
    #: review does NOT mean the reviewed length disagrees with the current extracted length —
    #: the fingerprint already excludes `steel_members.length_mm` — only that the evidence the
    #: review was computed from has changed.
    stale: bool = False


def _unavailable() -> ReviewedLengthReport:
    """The fail-closed answer: the state could not be read or re-validated."""
    return ReviewedLengthReport(
        available=False, by_mark={}, ambiguous_marks=frozenset(), review_revision=None,
    )


def reviewed_lengths_for_project(
    project_id: str, *, review_instance_id: str | None = None, client=None, repository=None,
) -> ReviewedLengthReport:
    """The project's reviewed member lengths, from its CURRENT recorded revision and nothing else.

    Reads the project's review state through the EXISTING repository read (so it is scoped to
    one project and to that project's current revision by construction), then derives the
    reviewed lengths from the recorded member-review answers. `client` is the caller's review
    read boundary (the report passes its own), defaulted to the repository's production client.

    STAGE 7X — `review_instance_id` narrows BOTH reads below to ONE review instance, so a
    request scoped to one of the project's documents cannot be answered from another
    document's review. It is `None` by default, which is the project-scoped read this
    function has always performed and is what every unnamed caller still gets. A caller that
    names an instance asks a narrower question; this function never chooses one, and a
    caller that cannot resolve one must not call it with a scope it does not have.

    The EVIDENCE-STALENESS comparison (STAGE 7I-D) reads the project's current evidence through
    the repository's OWN project-scoped reader `project_evidence_rows(project_id, repository=...)`
    — the same reader the snapshot writer fingerprints with — and compares it with the EXISTING
    `snapshot_is_stale`. `repository` is that reader's injection seam (the same `repository=`
    seam the review-opening workflow already uses); it is None in production.

    Never raises for a missing, unreadable or stale review: a project nobody has reviewed, a
    state that cannot be read, and evidence that has since changed are all ordinary outcomes
    this function states rather than failures.
    """
    if not isinstance(project_id, str) or not project_id.strip():
        raise ValueError("project_id must be a non-empty string.")

    try:
        state = read_connection_review_state(
            project_id, review_instance_id=review_instance_id, client=client
        )
    except Exception:
        # A state that cannot be read is not a state that says "not reviewed".
        return _unavailable()

    snapshot = state.snapshot
    if snapshot is None:
        # A None snapshot is TWO different facts the read reports the same way:
        #
        #   * the project has recorded NO revision at all (the ordinary state of a project
        #     nobody has resolved anything against) — every member is simply NOT REVIEWED; and
        #   * a revision header EXISTS but its snapshot could not be reconstructed (the store
        #     states the absence rather than rendering a partial review) — the review state is
        #     UNREADABLE, and saying "Not reviewed" there would be a false claim that nothing
        #     was recorded.
        #
        # `read_connection_review_state` reports both with `snapshot=None` and `revisions=()`,
        # so the distinction is NOT inferred from the missing snapshot: it is established from
        # the repository's OWN answer to "where is this project's review?", the same header read
        # (`latest_recorded_revision`) the rest of the system asks. A read that cannot answer is
        # itself indeterminate, so it fails closed too.
        try:
            recorded_revision = latest_recorded_revision(
                project_id, review_instance_id=review_instance_id, client=client
            )
        except Exception:
            return _unavailable()
        if recorded_revision is not None:
            # A revision is recorded but its snapshot could not be reconstructed.
            return _unavailable()
        return ReviewedLengthReport(
            available=True, by_mark={}, ambiguous_marks=frozenset(), review_revision=None,
        )

    # The state was read for THIS project; a snapshot that insists it belongs to another one is
    # refused rather than mixed into this project's schedule.
    if snapshot.project_id != state.project_id:
        return _unavailable()

    try:
        by_mark, ambiguous = _recorded_lengths(snapshot)
    except Exception:
        # A recorded member-review answer that cannot be re-read or re-validated is a store the
        # report cannot vouch for: fail closed for the whole read rather than show some marks'
        # values while hiding that others were unreadable.
        return _unavailable()

    stale = False
    if by_mark:
        # STAGE 7I-D — EVIDENCE STALENESS. A reviewed length may be shown only while the
        # persisted evidence the review was computed against is still the project's evidence.
        # The comparison is the EXISTING authority — `snapshot_is_stale` over the snapshot's
        # recorded `evidence_identity` and the current identity from the project's OWN evidence
        # reader (`project_evidence_rows` + `evidence_identity`) — so no staleness rule is
        # re-implemented here. It is performed ONLY when a reviewed value could otherwise be
        # shown (an empty `by_mark` has nothing to suppress).
        #
        # ANY failure to obtain EITHER side — a read error, an absent/malformed recorded identity,
        # a non-JSON row shape — is an INDETERMINATE comparison, which reads as UNAVAILABLE. It is
        # never treated as fresh: an unverifiable comparison is not a verified one.
        try:
            current_identity = evidence_identity(
                project_evidence_rows(project_id, repository=repository)
            )
            stale = snapshot_is_stale(snapshot, current_evidence_identity=current_identity)
        except Exception:
            return _unavailable()

    return ReviewedLengthReport(
        available=True, by_mark=by_mark, ambiguous_marks=ambiguous,
        review_revision=snapshot.review_revision, stale=stale,
    )


def _recorded_lengths(snapshot) -> tuple[dict[str, ReviewedMemberLength], frozenset[str]]:
    """The snapshot's reviewed lengths as `mark -> ReviewedMemberLength`, plus the ambiguous marks.

    A mark recorded by ONE package is unambiguous and attributed to it. A mark recorded by MORE
    than one package is ambiguous — the value is discarded and the mark named, so neither
    package's value is chosen. Only MEMBER_REVIEW_VALUES answers are read; every other recorded
    answer is another field's and is not this column's to show.
    """
    revision = snapshot.review_revision
    by_mark_packages: dict[str, dict[str, float]] = {}
    for item in snapshot.items:
        for resolution in resolutions_from_item(item):
            if resolution.answer_type != ANSWER_MEMBER_REVIEW_VALUES:
                continue
            # A reviewed value with no review package identity cannot be attributed to a
            # connection, so it is refused rather than shown under a blank package.
            if not isinstance(item.review_package_id, str) or not item.review_package_id.strip():
                raise ValueError(
                    "a recorded member-review answer carries no review package identity; a "
                    "reviewed length is never shown without the package that recorded it."
                )
            # Re-validate with the SAME validator the writer used; a payload it refuses is a
            # corrupted record and is propagated to the caller, which fails the whole read
            # closed. `resolutions_from_item` has already refused a partial payload.
            reviewed = _validate_member_review_values(resolution.answer)
            for mark, entry in reviewed.items():
                by_mark_packages.setdefault(mark, {})[item.review_package_id] = entry["length_mm"]

    by_mark: dict[str, ReviewedMemberLength] = {}
    ambiguous: set[str] = set()
    for mark, packages in by_mark_packages.items():
        if len(packages) == 1:
            package_id, length_mm = next(iter(packages.items()))
            by_mark[mark] = ReviewedMemberLength(
                mark=mark, length_mm=float(length_mm),
                review_package_id=package_id, review_revision=revision,
            )
        else:
            # More than one connection reviewed this mark. A bare mark does not identify which
            # member a value belongs to, so neither value is shown.
            ambiguous.add(mark)
    return by_mark, frozenset(ambiguous)
