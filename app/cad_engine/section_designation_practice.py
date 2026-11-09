"""Section designation resolution (practice rule R11).

Design drawings often abbreviate a hot-rolled section: ``200UB30`` for the 200UB29.8, ``150UB18``
for the 150UB18.0, ``230PFC`` for the 230x75 PFC.  A draughtsperson reads these without a second
thought; this module does the same, under the Detailer Practice Layer's discipline:

* a designation that already matches a published designation exactly is returned as EXACT — it is
  not an assumption and needs no rule;
* a shorthand that matches exactly ONE published designation is resolved as an assumption:
  status ``ASSUMED_STANDARD_PRACTICE``, rule id, citation, "confirm at engineer approval";
* a shorthand that matches none, or more than one, is returned UNRESOLVED with the reason.
  Nothing is guessed and nothing is extrapolated;
* nothing happens unless the caller passes a :class:`PracticeProfile` that enables ``R11``.

Only the designation is resolved here.  This module carries no section dimensions or properties
and never supplies any: those come from the section catalogue and its intake contract.

The series table below lists only designations whose names were checked against the published
catalogue; it grows by adding rows with a citation, never by inference.  Rule status:
``reviewed=False`` until the named reviewer (Blair) signs it off.
"""
from __future__ import annotations

import dataclasses
import re
from typing import Mapping

from app.cad_engine.detailer_practice import (
    CONFIRM_TEXT,
    STATUS_ASSUMED,
    PracticeProfile,
    PracticeRule,
)

__all__ = [
    "R11",
    "SERIES",
    "PRACTICE_PROFILE_R11",
    "STATUS_EXACT",
    "STATUS_UNRESOLVED",
    "DesignationResolution",
    "resolve_section_designation",
]

R11 = PracticeRule(
    rule_id="R11",
    title="Section designation shorthand",
    citation=("AS/NZS 3679.1 designations as listed in InfraBuild 'Hot Rolled and Structural "
              "Steel Products' 9th ed. 2019 (UB and PFC tables)"),
)

PRACTICE_PROFILE_R11 = PracticeProfile("r2-designation", frozenset({"R11"}))

STATUS_EXACT = "EXACT"
STATUS_UNRESOLVED = "UNRESOLVED"


@dataclasses.dataclass(frozen=True)
class _Entry:
    family: str          # "UB" or "PFC"
    depth: int           # serial depth number used in the designation
    mass: float | None   # kg/m for UB; None for PFC (one size per depth here)
    designation: str     # canonical designation (the form the intake contract accepts)
    local_key: str | None = None  # key the local catalogue already uses, when it differs


#: Published designations SteelSpec has checked.  Add a row only with a citation.
SERIES: tuple[_Entry, ...] = (
    _Entry("UB", 150, 18.0, "150UB18.0"),
    _Entry("UB", 200, 29.8, "200UB29.8"),
    _Entry("UB", 250, 31.4, "250UB31.4"),
    _Entry("PFC", 200, None, "200X75PFC", local_key="200PFC"),
    _Entry("PFC", 230, None, "230X75PFC"),
    _Entry("PFC", 250, None, "250X90PFC"),
)

_UB_RE = re.compile(r"^(\d{2,3})(UB|UC)(\d+(?:\.\d+)?)$")
_PFC_RE = re.compile(r"^(\d{2,3})(?:X(\d{2,3}))?PFC$")


@dataclasses.dataclass(frozen=True)
class DesignationResolution:
    """Outcome of resolving one printed designation."""

    printed: str
    resolved: str | None
    status: str
    reason: str
    #: the key to try in the section catalogue (may differ from ``resolved`` for older rows)
    catalogue_key: str | None = None
    rule_id: str | None = None
    rule_title: str | None = None
    source_citation: str | None = None
    review_requirement: str | None = None

    @property
    def is_assumption(self) -> bool:
        return self.status == STATUS_ASSUMED

    def note_text(self) -> str:
        if self.status == STATUS_ASSUMED:
            return (f"SECTION {self.printed} READ AS {self.resolved} ({self.rule_id}: "
                    f"{self.reason}) — {self.review_requirement}")
        if self.status == STATUS_UNRESOLVED:
            return f"SECTION {self.printed} NOT RESOLVED: {self.reason}"
        return f"SECTION {self.resolved}"

    def as_mapping(self) -> dict[str, object]:
        return dataclasses.asdict(self)


def _normalise(text: str) -> str:
    return re.sub(r"[\s_-]+", "", text).upper()


def resolve_section_designation(
    printed: object, practice: PracticeProfile | None
) -> DesignationResolution | None:
    """Resolve a printed section designation.

    Returns ``None`` when ``practice`` is absent or does not enable R11 (the default behaviour of
    every caller is unchanged), or when ``printed`` is not a non-empty string.
    """
    if practice is None or not practice.allows(R11.rule_id):
        return None
    if not isinstance(printed, str) or not printed.strip():
        return None
    text = _normalise(printed)

    # Exact matches first: a printed value always wins over an assumption.
    for entry in SERIES:
        if text == entry.designation.upper():
            return DesignationResolution(
                printed=printed, resolved=entry.designation, status=STATUS_EXACT,
                reason="matches a published designation exactly",
                catalogue_key=entry.local_key or entry.designation)

    m = _UB_RE.match(text)
    if m:
        depth, family, mass_text = int(m.group(1)), m.group(2), m.group(3)
        if family != "UB":
            return DesignationResolution(
                printed, None, STATUS_UNRESOLVED,
                f"no {family} designations are in SteelSpec's checked series table")
        if "." in mass_text:
            return DesignationResolution(
                printed, None, STATUS_UNRESOLVED,
                f"{printed} is not a published {depth}UB designation in the checked table")
        wanted = int(mass_text)
        hits = [e for e in SERIES
                if e.family == "UB" and e.depth == depth and e.mass is not None
                and int(e.mass + 0.5) == wanted]
        if len(hits) == 1:
            return _assumed(printed, hits[0],
                            f"{wanted} kg/m shorthand matches only {hits[0].designation} of "
                            f"the {depth}UB entries checked")
        return DesignationResolution(
            printed, None, STATUS_UNRESOLVED,
            f"{len(hits)} checked {depth}UB entries round to {wanted} kg/m"
            if hits else f"no checked {depth}UB entry rounds to {wanted} kg/m")

    m = _PFC_RE.match(text)
    if m:
        depth = int(m.group(1))
        width = int(m.group(2)) if m.group(2) else None
        hits = [e for e in SERIES if e.family == "PFC" and e.depth == depth]
        if width is not None:
            hits = [e for e in hits if e.designation.startswith(f"{depth}X{width}")]
        if len(hits) == 1:
            return _assumed(printed, hits[0],
                            f"{depth} deep PFC: {hits[0].designation} is the only entry of "
                            f"that depth in the checked table")
        return DesignationResolution(
            printed, None, STATUS_UNRESOLVED,
            f"no checked PFC entry of depth {depth}"
            + (f" and width {width}" if width else ""))

    return DesignationResolution(
        printed, None, STATUS_UNRESOLVED,
        "not a UB, UC or PFC designation SteelSpec can resolve (hollow sections, timber and "
        "others are outside this rule)")


def _assumed(printed: str, entry: _Entry, reason: str) -> DesignationResolution:
    return DesignationResolution(
        printed=printed, resolved=entry.designation, status=STATUS_ASSUMED, reason=reason,
        catalogue_key=entry.local_key or entry.designation, rule_id=R11.rule_id, rule_title=R11.title, source_citation=R11.citation,
        review_requirement=CONFIRM_TEXT)
