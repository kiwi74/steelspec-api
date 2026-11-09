"""M66F — the explicit freshness contract for outputs produced under a section decision.

WHY THIS EXISTS
===============
A section-identity decision now binds the exact catalogue row it was made against. When the
decision is superseded, or the catalogue row changes, an already-produced artifact was made
from data that no longer governs. The artifact must not keep appearing CURRENT merely because
its bytes still exist and still hash to the value recorded at generation time.

WHAT THE CONTRACT IS, AND IS NOT
================================
This module is pure. It compares:

  * the binding recorded WITH the output (when the producing path carried one), and
  * the binding on the decision that governs the member NOW, or the catalogue row read now.

It returns FRESH, STALE, UNVERIFIABLE or NOT_APPLICABLE. It never edits a file, never
rewrites a manifest and never deletes historical bytes. A caller that requires currency uses
`require_current`, which raises on anything but FRESH/NOT_APPLICABLE. An output with no
recorded binding but with a governing decision is UNVERIFIABLE — absence of evidence is not
freshness. An output with no decision at all is NOT_APPLICABLE: no decision authority governs
it, so this contract says nothing about it.
"""
from __future__ import annotations

import dataclasses
from collections.abc import Mapping
from typing import Any

from app.cad_engine.member_section_identities import (
    MemberSectionDecision,
    catalogue_binding,
    catalogue_binding_digest,
)

__all__ = [
    "SECTION_OUTPUT_FRESH",
    "SECTION_OUTPUT_STALE",
    "SECTION_OUTPUT_UNVERIFIABLE",
    "SECTION_OUTPUT_NOT_APPLICABLE",
    "SectionOutputFreshness",
    "StaleSectionOutputRefused",
    "assess_section_output",
    "require_current_section_output",
]

SECTION_OUTPUT_FRESH = "FRESH"
SECTION_OUTPUT_STALE = "STALE"
SECTION_OUTPUT_UNVERIFIABLE = "UNVERIFIABLE"
SECTION_OUTPUT_NOT_APPLICABLE = "NOT_APPLICABLE"


class StaleSectionOutputRefused(RuntimeError):
    """An output cannot be presented as current under the governing decision."""

    def __init__(self, freshness: "SectionOutputFreshness"):
        super().__init__(freshness.reason)
        self.code = freshness.status
        self.freshness = freshness


@dataclasses.dataclass(frozen=True)
class SectionOutputFreshness:
    status: str
    reason: str
    decision_id: str | None = None
    recorded_digest: str | None = None
    current_digest: str | None = None


def assess_section_output(
    *,
    recorded_binding: Mapping[str, Any] | None,
    decision: MemberSectionDecision | None,
    catalogue_row: Mapping[str, Any] | None = None,
    catalogue_version: Any = None,
) -> SectionOutputFreshness:
    """Compare an output's recorded binding with the governing decision/catalogue.

    `recorded_binding` is the binding the producing path wrote beside the output (for
    example on a single-part expectation). `decision` is the CURRENT governing decision for
    that member, or None when none governs. `catalogue_row` is the exact current catalogue
    row when the caller has read it; when supplied it is the authority and the decision's
    stored binding is not trusted as current.
    """
    recorded_digest = catalogue_binding_digest(recorded_binding)
    if decision is None:
        if recorded_binding is None:
            return SectionOutputFreshness(
                SECTION_OUTPUT_NOT_APPLICABLE,
                "no section-identity decision governs this output; the decision freshness "
                "contract does not apply.",
            )
        return SectionOutputFreshness(
            SECTION_OUTPUT_STALE,
            "the output records a section-decision binding, but no section-identity decision "
            "governs the member now.",
            recorded_digest=recorded_digest,
        )
    current_digest = catalogue_binding_digest(decision.catalogue_binding)
    if not decision.resolved:
        return SectionOutputFreshness(
            SECTION_OUTPUT_STALE,
            f"decision {decision.decision_id!r} no longer resolves a section identity.",
            decision_id=decision.decision_id,
            recorded_digest=recorded_digest,
            current_digest=current_digest,
        )
    if recorded_binding is None:
        return SectionOutputFreshness(
            SECTION_OUTPUT_UNVERIFIABLE,
            f"the output records no catalogue binding, so it cannot be shown to have been "
            f"produced under decision {decision.decision_id!r}.",
            decision_id=decision.decision_id,
            current_digest=current_digest,
        )
    if catalogue_row is not None:
        current = catalogue_binding(
            catalogue_row, catalogue_version=catalogue_version)
        current_digest = current["digest"]
    if recorded_digest is None:
        return SectionOutputFreshness(
            SECTION_OUTPUT_UNVERIFIABLE,
            "the output's recorded catalogue binding carries no valid digest.",
            decision_id=decision.decision_id,
            current_digest=current_digest,
        )
    if current_digest is None:
        return SectionOutputFreshness(
            SECTION_OUTPUT_UNVERIFIABLE,
            f"decision {decision.decision_id!r} records no catalogue binding.",
            decision_id=decision.decision_id,
            recorded_digest=recorded_digest,
        )
    if recorded_digest != current_digest:
        return SectionOutputFreshness(
            SECTION_OUTPUT_STALE,
            f"the output was produced under catalogue binding {recorded_digest!r}, but the "
            f"governing decision/catalogue is {current_digest!r}; revalidation is required.",
            decision_id=decision.decision_id,
            recorded_digest=recorded_digest,
            current_digest=current_digest,
        )
    return SectionOutputFreshness(
        SECTION_OUTPUT_FRESH,
        f"the output's catalogue binding matches governing decision "
        f"{decision.decision_id!r}.",
        decision_id=decision.decision_id,
        recorded_digest=recorded_digest,
        current_digest=current_digest,
    )


def require_current_section_output(
    *,
    recorded_binding: Mapping[str, Any] | None,
    decision: MemberSectionDecision | None,
    catalogue_row: Mapping[str, Any] | None = None,
    catalogue_version: Any = None,
) -> SectionOutputFreshness:
    """`assess_section_output`, refusing anything not FRESH or NOT_APPLICABLE."""
    freshness = assess_section_output(
        recorded_binding=recorded_binding,
        decision=decision,
        catalogue_row=catalogue_row,
        catalogue_version=catalogue_version,
    )
    if freshness.status not in (SECTION_OUTPUT_FRESH, SECTION_OUTPUT_NOT_APPLICABLE):
        raise StaleSectionOutputRefused(freshness)
    return freshness
