"""MILESTONE — EXPLICIT-ONLY ASSEMBLY MEMBERSHIP.

WHAT THIS IS
============
One pure, read-only resolver that answers ONE question about ONE fabrication mark:

    "does the SOURCE explicitly place mark M in assembly A?"

and, when it does not, WHY. It reads the recorded page captures; it performs no I/O, builds no
geometry, writes nothing and calls no model.

THE ONE RULE. A mark belongs to an assembly ONLY when a source statement SAYS SO — a member row
whose own `assembly_reference` names that assembly. NOTHING ELSE ESTABLISHES MEMBERSHIP:
co-location on a GA sheet, a similar section, length, plate or connection detail, a nearby label,
the mark's own name, or the mark and the assembly merely sharing a page. Those leave the
relationship UNRESOLVED. This module never equates an engineering member identifier with a
fabrication mark, and never infers a relationship from geometry.

AN ABSENT OR UNREADABLE SOURCE IS NOT A NEGATIVE FINDING.
  * a mark whose rows carry no `assembly_reference`      -> UNRESOLVED, NO_ASSEMBLY_REFERENCE
  * a mark with NO row at all                            -> UNRESOLVED, MARK_NOT_FOUND
  * a page whose extraction FAILED                        -> UNRESOLVED, UNREADABLE_EXTRACTION
    (the page was never read, so it can neither support nor refute a membership)
  * a row naming a DIFFERENT assembly                     -> UNRESOLVED, CONFLICTING_ASSEMBLY
  * no captures supplied at all                           -> UNRESOLVED, NO_CAPTURE

Only `EXPLICIT` (an explicit source statement, with no contradicting row) is a positive result.
"""
from __future__ import annotations

import dataclasses
from collections.abc import Mapping, Sequence
from typing import Any

__all__ = [
    "ASSEMBLY_MEMBERSHIP_EXPLICIT",
    "ASSEMBLY_MEMBERSHIP_UNRESOLVED",
    "MEMBERSHIP_STATES",
    "MEMBERSHIP_EXPLICIT_STATEMENT",
    "MEMBERSHIP_NO_CAPTURE",
    "MEMBERSHIP_MARK_NOT_FOUND",
    "MEMBERSHIP_NO_ASSEMBLY_REFERENCE",
    "MEMBERSHIP_CONFLICTING_ASSEMBLY",
    "MEMBERSHIP_UNREADABLE_EXTRACTION",
    "MEMBERSHIP_REASONS",
    "AssemblyMembership",
    "assembly_membership",
    "StatedAssemblyMembership",
    "stated_references",
    "assembly_membership_across_pages",
]

ASSEMBLY_MEMBERSHIP_EXPLICIT = "EXPLICIT"
ASSEMBLY_MEMBERSHIP_UNRESOLVED = "UNRESOLVED"
MEMBERSHIP_STATES = (ASSEMBLY_MEMBERSHIP_EXPLICIT, ASSEMBLY_MEMBERSHIP_UNRESOLVED)

#: The reason every result carries. EXPLICIT has exactly one; UNRESOLVED has five, one per way the
#: evidence falls short — never collapsed into a single "unknown".
MEMBERSHIP_EXPLICIT_STATEMENT = "EXPLICIT_SOURCE_STATEMENT"
MEMBERSHIP_NO_CAPTURE = "NO_CAPTURE"
MEMBERSHIP_MARK_NOT_FOUND = "MARK_NOT_FOUND"
MEMBERSHIP_NO_ASSEMBLY_REFERENCE = "NO_ASSEMBLY_REFERENCE"
MEMBERSHIP_CONFLICTING_ASSEMBLY = "CONFLICTING_ASSEMBLY"
MEMBERSHIP_UNREADABLE_EXTRACTION = "UNREADABLE_EXTRACTION"
MEMBERSHIP_REASONS = (
    MEMBERSHIP_EXPLICIT_STATEMENT, MEMBERSHIP_NO_CAPTURE, MEMBERSHIP_MARK_NOT_FOUND,
    MEMBERSHIP_NO_ASSEMBLY_REFERENCE, MEMBERSHIP_CONFLICTING_ASSEMBLY,
    MEMBERSHIP_UNREADABLE_EXTRACTION,
)


@dataclasses.dataclass(frozen=True)
class AssemblyMembership:
    """One mark's membership in one assembly, as the SOURCE states it.

    `state` is EXPLICIT or UNRESOLVED; `reason` is one of MEMBERSHIP_REASONS; `provenance` names
    the page(s) that carried an explicit statement (empty otherwise). A result is a STATEMENT
    about evidence, not a fabrication claim.
    """
    mark: str
    assembly_reference: str
    state: str
    reason: str
    provenance: tuple[str, ...] = ()

    @property
    def explicit(self) -> bool:
        return self.state == ASSEMBLY_MEMBERSHIP_EXPLICIT


def _value(source: Any, name: str, default: Any = None) -> Any:
    if isinstance(source, Mapping):
        return source.get(name, default)
    return getattr(source, name, default)


def _text(value: Any) -> str | None:
    return value.strip() if isinstance(value, str) and value.strip() else None


def _page_label(page: Any) -> str:
    drawing = _text(_value(page, "drawing_number")) or _text(_value(page, "drawing_title")) or "?"
    number = _value(page, "page_number")
    label = f"drawing {drawing} page {number}"
    revision = _text(_value(page, "revision"))
    return f"{label} revision {revision}" if revision else label


def _result(mark: str, assembly: str, state: str, reason: str,
            provenance: tuple[str, ...] = ()) -> AssemblyMembership:
    return AssemblyMembership(mark=mark, assembly_reference=assembly, state=state, reason=reason,
                              provenance=provenance)


def assembly_membership(mark: str, assembly_reference: str, captures: Sequence[Any] | None
                        ) -> AssemblyMembership:
    """Whether the captures EXPLICITLY place `mark` in `assembly_reference`, and why not if not.

    `captures` are page readings — `PageExtraction` objects or plain mappings with the same field
    names (`page_number`, `drawing_number`, `raw_members`, `parse_failed`) — exactly the shapes
    `app.cad_engine.project_extraction_intake` already accepts. It reads each member row's OWN
    `assembly_reference`; a row that names none contributes nothing, and a member row is matched
    to `mark` by EXACT string, never by resemblance.
    """
    if _text(mark) is None:
        raise ValueError("mark must be a non-empty string.")
    if _text(assembly_reference) is None:
        raise ValueError("assembly_reference must be a non-empty string.")
    mark, assembly = mark.strip(), assembly_reference.strip()

    pages = [page for page in (captures or ())]
    if not pages:
        return _result(mark, assembly, ASSEMBLY_MEMBERSHIP_UNRESOLVED, MEMBERSHIP_NO_CAPTURE)

    explicit: list[str] = []
    conflicting = False
    found_mark = False
    unreadable = False
    for page in pages:
        # A page whose extraction FAILED was never read: it can neither support nor refute a
        # membership, so it is recorded as unreadable and contributes nothing else.
        if bool(_value(page, "parse_failed", False)):
            unreadable = True
            continue
        for raw in _value(page, "raw_members", []) or ():
            if not isinstance(raw, Mapping) or raw.get("mark") != mark:
                continue
            found_mark = True
            reference = _text(raw.get("assembly_reference"))
            if reference is None:
                continue
            if reference == assembly:
                explicit.append(_page_label(page))
            else:
                conflicting = True

    if explicit and not conflicting:
        return _result(mark, assembly, ASSEMBLY_MEMBERSHIP_EXPLICIT, MEMBERSHIP_EXPLICIT_STATEMENT,
                       tuple(dict.fromkeys(explicit)))
    if conflicting:
        return _result(mark, assembly, ASSEMBLY_MEMBERSHIP_UNRESOLVED,
                       MEMBERSHIP_CONFLICTING_ASSEMBLY)
    if unreadable:
        return _result(mark, assembly, ASSEMBLY_MEMBERSHIP_UNRESOLVED,
                       MEMBERSHIP_UNREADABLE_EXTRACTION)
    if found_mark:
        return _result(mark, assembly, ASSEMBLY_MEMBERSHIP_UNRESOLVED,
                       MEMBERSHIP_NO_ASSEMBLY_REFERENCE)
    return _result(mark, assembly, ASSEMBLY_MEMBERSHIP_UNRESOLVED, MEMBERSHIP_MARK_NOT_FOUND)


#: A sentinel asked of `assembly_membership` when NO assembly is requested: no source row can carry
#: it, so the resolver returns the mark's OWN absence reason (NOT_FOUND / NO_REFERENCE / UNREADABLE /
#: NO_CAPTURE) instead of an invented membership.
_UNSTATED = "\x00NO-ASSEMBLY-REQUESTED"


@dataclasses.dataclass(frozen=True)
class StatedAssemblyMembership:
    """One mark's membership across ALL pages, for the assembly the SOURCE states (or none).

    `assembly_reference` is the ONE assembly the source states for the mark across every readable
    page, or None when the source states none or states more than one. `state`, `reason` and
    `provenance` are the resolver's own, computed over every page — never only the first.
    """
    mark: str
    assembly_reference: str | None
    state: str
    reason: str
    provenance: tuple[str, ...] = ()

    @property
    def explicit(self) -> bool:
        return self.state == ASSEMBLY_MEMBERSHIP_EXPLICIT


def stated_references(mark: str, captures: Sequence[Any] | None) -> tuple[str, ...]:
    """Every DISTINCT `assembly_reference` the READABLE pages state for `mark`, in page order.

    A page whose extraction failed states nothing; a mark matched by exact string only. This is the
    raw material of the across-pages reconciliation — it never chooses, it only reports.
    """
    if _text(mark) is None:
        raise ValueError("mark must be a non-empty string.")
    mark = mark.strip()
    seen: list[str] = []
    for page in (captures or ()):
        if bool(_value(page, "parse_failed", False)):
            continue
        for raw in _value(page, "raw_members", []) or ():
            if not isinstance(raw, Mapping) or raw.get("mark") != mark:
                continue
            reference = _text(raw.get("assembly_reference"))
            if reference is not None and reference not in seen:
                seen.append(reference)
    return tuple(seen)


def assembly_membership_across_pages(
    mark: str, captures: Sequence[Any] | None, *, requested_assembly: str | None = None,
) -> StatedAssemblyMembership:
    """The mark's membership, computed over EVERY page and reconciled with the source's own words.

    `requested_assembly`, when given, is the ordinary question — is this mark in THAT assembly.
    When it is None the assembly asked about is the ONE the source states for the mark:

      * exactly one distinct statement across every page  -> that assembly (EXPLICIT if nothing
        contradicts it);
      * MORE than one distinct statement                  -> UNRESOLVED / CONFLICTING_ASSEMBLY, no
        reference chosen;
      * none stated                                       -> the resolver's OWN absence reason
        (NO_ASSEMBLY_REFERENCE / MARK_NOT_FOUND / UNREADABLE_EXTRACTION / NO_CAPTURE).

    LATER-PAGE EVIDENCE IS NEVER DISCARDED, and no relationship is ever inferred from a mark and an
    assembly merely sharing a page, a section, a length or a location.
    """
    if _text(mark) is None:
        raise ValueError("mark must be a non-empty string.")
    mark = mark.strip()

    target = _text(requested_assembly)
    stated: str | None = target
    if target is None:
        references = stated_references(mark, captures)
        if len(references) > 1:
            return StatedAssemblyMembership(mark=mark, assembly_reference=None,
                                            state=ASSEMBLY_MEMBERSHIP_UNRESOLVED,
                                            reason=MEMBERSHIP_CONFLICTING_ASSEMBLY)
        target, stated = (references[0], references[0]) if references else (_UNSTATED, None)

    result = assembly_membership(mark, target, captures)
    return StatedAssemblyMembership(mark=mark, assembly_reference=stated, state=result.state,
                                    reason=result.reason, provenance=result.provenance)
