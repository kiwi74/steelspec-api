"""J63G2 (Stage 3A) — IS A PLATE'S HOLE DATUM DECIDED ENOUGH TO PLACE THE HOLES? (readiness)

WHAT THIS IS
============
One pure preflight over a recorded datum decision and the plate's own SOURCE evidence, and one
pure projection that produces a NEW source detail only when that preflight succeeds. It reads
mappings and returns codes and a value; it performs no I/O, builds nothing, imports no CAD and
places nothing.

IT DECIDES NOTHING THE HUMAN DID NOT DECIDE, AND IT APPLIES NOTHING THE SOURCE DOES NOT SUPPORT.
Every judgement it reports is one an existing authority already made — the decision KIND is
`plate_hole_datum.py`'s own vocabulary, the record's SHAPE is `validate_datum_decision`, and
whether the store answered is the repository's `PlateHoleDatumDecisionRead`. What this module adds
is the ONE question neither answers: does the SOURCE the drawing actually states support the
datum the human recorded? If it does not — an offset the source prints no competing value for, a
chain that does not close, a source that is missing or for another plate — the holes stay
unplaced and this module says why.

ONE DECISION GOVERNS: the one at the HIGHEST `review_revision`, WHATEVER ITS KIND.
A later `UNRESOLVED` or `REJECTED` decision therefore SUPERSEDES an earlier resolved one, exactly
as the plate-joint gate reads its own history. Two rows at the governing revision cannot be told
apart, so neither is chosen; a row that no longer holds together is not read as one that resolved
anything; and an absent store is reported as UNAVAILABLE, NEVER as an empty history.

WHAT A RESOLVED PROJECTION IS, AND IS NOT
=========================================
It resolves EXACTLY ONE thing — the hole-datum ambiguity: which end the chain is measured from,
and which of the source's competing dimensions governs — and it does so by returning a new source
detail whose `datum_origin` is stated and whose `competing_dimensions_mm` is cleared ONLY because
the human stated the interpretation. It authorises NOTHING ELSE: no mating member, no weld face,
no weld extent, no plate placement and no complete connection is resolved by it, and it produces
no coordinate — a caller may later hand the projected detail to `resolve_hole_placement`, whose
own checks are untouched and unweakened.

A SOURCE-MODEL LIMITATION, STATED PLAINLY
=========================================
`PlateHoleDetail` carries NO plate identity: it names a drawing and a page, never a mark. So this
module CANNOT prove from the source object alone that the evidence belongs to the requested plate.
It therefore takes the plate mark the source is FOR as an EXPLICIT argument (`source_mark`), the
caller's own assertion of that binding, and REFUSES unless `source_mark == plate_mark`. It does
not invent an identity the source model cannot express, and it does not treat a drawing name as a
mark.
"""
from __future__ import annotations

import dataclasses
from collections.abc import Mapping, Sequence
from typing import Any

from app.cad_engine.plate_hole_datum import (
    CHAIN_AXIS_LENGTH,
    CHAIN_AXIS_WIDTH,
    CHAIN_AXES,
    INTERPRETATION_SAME,
    RESOLVED_KINDS,
    PlateHoleDatumDecision,
    PlateHoleDatumDecisionRead,
    validate_datum_decision,
)
from app.cad_engine.plate_hole_detail import DATUM_ORIGINS, PlateHoleDetail
from app.cad_engine.reviewed_core import (
    GOVERNING_AMBIGUOUS,
    GOVERNING_NO_USABLE_REVISION,
    governing_row,
)

__all__ = [
    "PLATE_HOLE_DATUM_STORE_UNAVAILABLE",
    "PLATE_HOLE_DATUM_REVIEW_REQUIRED",
    "PLATE_HOLE_DATUM_SOURCE_MISSING",
    "PLATE_HOLE_DATUM_SOURCE_UNSUPPORTED",
    "BLOCKER_CODES",
    "STORE_READ",
    "STORE_UNAVAILABLE",
    "HoleDatumReadiness",
    "hole_datum_readiness",
    "hole_datum_readiness_from_source_facts",
    "project_hole_datum_detail",
    "project_hole_datum_detail_for_axes",
]

#: The decision store could not be read at all — an unapplied migration, or a read that failed.
#: Deliberately DISTINCT from an empty history: one is unknown, the other is decided-nothing.
PLATE_HOLE_DATUM_STORE_UNAVAILABLE = "PLATE_HOLE_DATUM_STORE_UNAVAILABLE"
#: A human must decide the datum: none is recorded, the latest one is unresolved or rejected, or
#: the recorded history cannot be interpreted unambiguously (a tie, an unusable revision, a row
#: that does not hold together, a row for a different project/plate/axis, or invalid evidence).
PLATE_HOLE_DATUM_REVIEW_REQUIRED = "PLATE_HOLE_DATUM_REVIEW_REQUIRED"
#: The authoritative SOURCE detail for this plate is not in hand (absent, or bound to another
#: mark). The decision may be valid; there is nothing to check it against.
PLATE_HOLE_DATUM_SOURCE_MISSING = "PLATE_HOLE_DATUM_SOURCE_MISSING"
#: A valid resolved decision exists, but the SOURCE does not support it: an offset the source
#: prints no value for, a chain that does not close on the plate's own dimension, a chain of the
#: wrong shape, or a source that contradicts the recorded end.
PLATE_HOLE_DATUM_SOURCE_UNSUPPORTED = "PLATE_HOLE_DATUM_SOURCE_UNSUPPORTED"
BLOCKER_CODES = (
    PLATE_HOLE_DATUM_STORE_UNAVAILABLE,
    PLATE_HOLE_DATUM_REVIEW_REQUIRED,
    PLATE_HOLE_DATUM_SOURCE_MISSING,
    PLATE_HOLE_DATUM_SOURCE_UNSUPPORTED,
)

STORE_READ = "READ"
STORE_UNAVAILABLE = "UNAVAILABLE"
_TOLERANCE_MM = 1e-6


@dataclasses.dataclass(frozen=True)
class HoleDatumReadiness:
    """One plate's hole-datum readiness, as plain data.

    `store_state` distinguishes a store that was READ from one that was UNAVAILABLE, so a caller
    can never read "no decisions" out of a store nobody could open. `decision_kind` is the kind
    the governing decision states, or None. `blockers` is a subset of `BLOCKER_CODES`. `governing`
    is the resolved decision the projection would apply — present ONLY when `ready` is True.
    """
    plate_mark: str
    chain_axis: str
    decision_kind: str | None
    store_state: str
    blockers: tuple[str, ...]
    note: str
    governing: PlateHoleDatumDecision | None = None

    @property
    def ready(self) -> bool:
        """True exactly when a resolved datum governs AND the source supports it — NOT that any
        hole is placed, and NOT that any other gate is satisfied."""
        return self.store_state == STORE_READ and not self.blockers

    @property
    def provenance(self) -> str | None:
        """The 7V provenance label the governing decision's value carries, or None."""
        return self.governing.provenance if self.governing is not None else None


def _as_tuple(value: Any) -> tuple[float, ...] | None:
    """A chain as a tuple of reals, or None. A stored `numeric[]` comes back as a list."""
    if value is None:
        return None
    if isinstance(value, (str, bytes)) or not isinstance(value, Sequence):
        return None
    return tuple(value)


def _finite(values: Any) -> tuple[float, ...]:
    out: list[float] = []
    for value in values or ():
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            continue
        number = float(value)
        if number == number and number not in (float("inf"), float("-inf")):
            out.append(number)
    return tuple(out)


def _source_chain(detail: PlateHoleDetail, chain_axis: str) -> tuple[float, ...]:
    """The source's own chain on one axis — the plate's dimension is the sum of this chain."""
    chain = (detail.chain_along_length_mm if chain_axis == CHAIN_AXIS_LENGTH
             else detail.chain_along_width_mm)
    return _finite(chain)


def _decision_from_row(row: Mapping[str, Any]) -> PlateHoleDatumDecision | None:
    """The governing row as a record, or None when it cannot be read as one."""
    try:
        return PlateHoleDatumDecision(
            project_id=row["project_id"], plate_mark=row["plate_mark"],
            chain_axis=row["chain_axis"], decision_kind=row["decision_kind"],
            rationale=row["rationale"], datum_end=row.get("datum_end"),
            datum_end_statement=row.get("datum_end_statement"),
            dimension_interpretation=row.get("dimension_interpretation"),
            governing_offset_mm=row.get("governing_offset_mm"),
            governing_chain_mm=_as_tuple(row.get("governing_chain_mm")),
            evidence_document_id=row.get("evidence_document_id"),
            evidence_page=row.get("evidence_page"), reviewer=row.get("reviewer"),
            review_revision=row.get("review_revision"), decision_id=row.get("id"),
            recorded_at=row.get("recorded_at"),
        )
    except (KeyError, TypeError):
        return None


def _review(plate_mark: str, chain_axis: str, kind: str | None, note: str) -> HoleDatumReadiness:
    return HoleDatumReadiness(plate_mark, chain_axis, kind, STORE_READ,
                              (PLATE_HOLE_DATUM_REVIEW_REQUIRED,), note)


def _source_for(plate_mark: str, chain_axis: str, kind: str | None, code: str,
                note: str) -> HoleDatumReadiness:
    return HoleDatumReadiness(plate_mark, chain_axis, kind, STORE_READ, (code,), note)


def hole_datum_readiness(
    plate_mark: str,
    chain_axis: str,
    read: PlateHoleDatumDecisionRead,
    *,
    project_id: str | None = None,
    source_mark: str | None = None,
    source_detail: PlateHoleDetail | None = None,
) -> HoleDatumReadiness:
    """Whether this plate's hole datum is decided enough to project, and what is missing if not.

    `read` is what a read of the decision store produced — its rows AND whether the store answered.
    `source_mark` is the plate the `source_detail` is FOR (the source object carries no mark of its
    own; see the module note). `project_id`, when given, must be the project the decision was
    recorded for. Nothing here reads a database or draws anything.
    """
    present = (source_detail is not None and isinstance(source_mark, str)
               and source_mark.strip() == plate_mark)
    return _readiness(
        plate_mark, chain_axis, read, project_id=project_id, source_present=present,
        source_chain=_source_chain(source_detail, chain_axis) if present else (),
        source_competing=_finite(source_detail.competing_dimensions_mm) if present else (),
        source_datum_end=source_detail.datum_origin if present else None)


def hole_datum_readiness_from_source_facts(
    plate_mark: str,
    chain_axis: str,
    read: PlateHoleDatumDecisionRead,
    *,
    project_id: str | None = None,
    source_present: bool = True,
    source_chain: Sequence[float] = (),
    source_competing: Sequence[float] = (),
    source_datum_end: str | None = None,
) -> HoleDatumReadiness:
    """The SAME readiness, with the source's OWN facts supplied directly instead of a detail object.

    This is the entry the source-evidence integration uses: a validated `PlateHoleSourceEvidence`
    carries exactly the facts the source checks need — the chain on this axis, the competing
    dimensions, and the datum end the source states (or none) — and NO `PlateHoleDetail` is built,
    because the evidence does not carry the other axis's chain, a hole count or a diameter and
    manufacturing them would be inventing source facts. Every decision-side rule is IDENTICAL to
    `hole_datum_readiness`; only where the source facts come from differs.
    """
    return _readiness(
        plate_mark, chain_axis, read, project_id=project_id, source_present=bool(source_present),
        source_chain=tuple(source_chain), source_competing=tuple(source_competing),
        source_datum_end=source_datum_end)


def _readiness(
    plate_mark: str,
    chain_axis: str,
    read: PlateHoleDatumDecisionRead,
    *,
    project_id: str | None,
    source_present: bool,
    source_chain: Sequence[float],
    source_competing: Sequence[float],
    source_datum_end: str | None,
) -> HoleDatumReadiness:
    if not isinstance(plate_mark, str) or not plate_mark.strip():
        raise ValueError("plate_mark must be a non-empty str.")
    if chain_axis not in CHAIN_AXES:
        raise ValueError(f"chain_axis must be one of {list(CHAIN_AXES)} (got {chain_axis!r}).")

    if not read.store_read:
        return HoleDatumReadiness(
            plate_mark, chain_axis, None, STORE_UNAVAILABLE,
            (PLATE_HOLE_DATUM_STORE_UNAVAILABLE,),
            "the decision store could not be read; this is NOT a plate with no decision — it is a "
            "plate whose decisions are unknown.")

    rows = [row for row in read.decisions if isinstance(row, Mapping)]
    if not rows:
        return _review(plate_mark, chain_axis, None,
                       "no datum decision is recorded for this plate.")

    # The governing decision is the one at the HIGHEST revision. A row without a usable revision
    # cannot govern; two at the governing revision cannot be told apart and neither is chosen.
    selection = governing_row(rows)
    if selection.reason == GOVERNING_NO_USABLE_REVISION:
        return _review(plate_mark, chain_axis, None,
                       "every recorded row for this plate lacks a usable review revision.")
    if selection.reason == GOVERNING_AMBIGUOUS:
        return _review(plate_mark, chain_axis, None,
                       f"{selection.count} decisions share revision {selection.revision}; which "
                       "governs cannot be told from the record.")
    row = selection.row
    kind = row.get("decision_kind") if isinstance(row.get("decision_kind"), str) else None

    # The governing row must hold together — the record's own rules, applied to the stored row.
    try:
        validate_datum_decision(
            project_id=row.get("project_id"), plate_mark=row.get("plate_mark"),
            chain_axis=row.get("chain_axis"), decision_kind=row.get("decision_kind"),
            rationale=row.get("rationale"), datum_end=row.get("datum_end"),
            datum_end_statement=row.get("datum_end_statement"),
            dimension_interpretation=row.get("dimension_interpretation"),
            governing_offset_mm=row.get("governing_offset_mm"),
            governing_chain_mm=row.get("governing_chain_mm"),
            evidence_document_id=row.get("evidence_document_id"),
            evidence_page=row.get("evidence_page"),
        )
    except ValueError:
        return _review(plate_mark, chain_axis, kind,
                       "the governing decision does not hold together; it is not read as one that "
                       "resolved anything.")

    if project_id is not None and row.get("project_id") != project_id:
        return _review(plate_mark, chain_axis, kind,
                       f"the governing decision was recorded for project {row.get('project_id')!r}, "
                       "not this one.")
    if row.get("plate_mark") != plate_mark:
        return _review(plate_mark, chain_axis, kind,
                       f"the governing decision records plate {row.get('plate_mark')!r}, not "
                       f"{plate_mark!r}.")
    if row.get("chain_axis") != chain_axis:
        return _review(plate_mark, chain_axis, kind,
                       f"the governing decision addresses the {row.get('chain_axis')!r} chain, "
                       f"not {chain_axis!r}.")
    if kind not in RESOLVED_KINDS:
        return _review(plate_mark, chain_axis, kind,
                       f"the governing decision is {kind}: a human must decide the datum.")

    decision = _decision_from_row(row)
    if decision is None or decision.datum_end not in DATUM_ORIGINS:
        return _review(plate_mark, chain_axis, kind,
                       "the governing decision states no readable datum end.")

    # SOURCE — the authoritative evidence the decision must be checked against.
    if not source_present:
        return _source_for(plate_mark, chain_axis, kind, PLATE_HOLE_DATUM_SOURCE_MISSING,
                           "the authoritative source evidence for this plate is not in hand; the "
                           "decision cannot be checked against the drawing.")
    source_chain = tuple(source_chain)
    if not source_chain:
        return _source_for(plate_mark, chain_axis, kind, PLATE_HOLE_DATUM_SOURCE_UNSUPPORTED,
                           f"the source states no hole chain on the {chain_axis} axis, so the "
                           "decision cannot be checked.")
    if source_datum_end is not None and source_datum_end != decision.datum_end:
        return _source_for(plate_mark, chain_axis, kind, PLATE_HOLE_DATUM_SOURCE_UNSUPPORTED,
                           "the source already states a datum end the decision contradicts; which "
                           "end governs is ambiguous.")

    # OFFSET — a SAME_DIMENSION reading must name an offset the source prints for this offset.
    if decision.dimension_interpretation == INTERPRETATION_SAME:
        offset = float(decision.governing_offset_mm)          # validated finite by the record rules
        competing = _finite(source_competing)
        if competing:
            if not any(abs(offset - value) <= _TOLERANCE_MM for value in competing):
                return _source_for(
                    plate_mark, chain_axis, kind, PLATE_HOLE_DATUM_SOURCE_UNSUPPORTED,
                    f"the decision's offset {offset:g} mm is not one of the dimensions the source "
                    f"prints for this offset ({sorted(competing)}); the source does not support it.")
        elif abs(offset - source_chain[0]) > _TOLERANCE_MM:
            return _source_for(
                plate_mark, chain_axis, kind, PLATE_HOLE_DATUM_SOURCE_UNSUPPORTED,
                f"the decision's offset {offset:g} mm is not the offset the source prints "
                f"({source_chain[0]:g} mm), and the source prints no competing dimension for it.")

    # CLOSURE — a stated governing chain must have the source's shape and close on the plate.
    chain = _as_tuple(decision.governing_chain_mm)
    if chain is not None:
        if len(chain) != len(source_chain):
            return _source_for(
                plate_mark, chain_axis, kind, PLATE_HOLE_DATUM_SOURCE_UNSUPPORTED,
                f"the governing chain {tuple(chain)} has {len(chain)} segments where the source's "
                f"own chain has {len(source_chain)}; it does not describe this chain.")
        if abs(sum(chain) - sum(source_chain)) > _TOLERANCE_MM:
            return _source_for(
                plate_mark, chain_axis, kind, PLATE_HOLE_DATUM_SOURCE_UNSUPPORTED,
                f"the governing chain {tuple(chain)} does not close on the plate's own "
                f"{sum(source_chain):g} mm {chain_axis} dimension.")

    return HoleDatumReadiness(
        plate_mark, chain_axis, kind, STORE_READ, (),
        "a resolved datum governs and the source supports it. This resolves the HOLE DATUM ONLY: "
        "no carrier, joint, weld, placement or connection is resolved, and no coordinate is built "
        "here.", governing=decision)


def project_hole_datum_detail(
    source_detail: PlateHoleDetail, readiness: HoleDatumReadiness,
) -> PlateHoleDetail:
    """A NEW source detail with the datum applied — or the ORIGINAL, unchanged, when not ready.

    Only when `readiness.ready` is True: `datum_origin` is set from the governing decision and
    `competing_dimensions_mm` is cleared, because the human stated which competing value governs;
    a `governing_chain_mm` the decision states replaces the source's chain on its axis. Every
    other field — the hole count, the diameter, the drawing, the page, the note — is copied
    verbatim, so the projection's PROVENANCE is the source's own. The input is never mutated.
    """
    if not readiness.ready or readiness.governing is None:
        return source_detail
    decision = readiness.governing
    updates: dict[str, Any] = {
        "datum_origin": decision.datum_end,
        "competing_dimensions_mm": (),
    }
    chain = _as_tuple(decision.governing_chain_mm)
    if chain is not None:
        if readiness.chain_axis == CHAIN_AXIS_LENGTH:
            updates["chain_along_length_mm"] = chain
        else:
            updates["chain_along_width_mm"] = chain
    return dataclasses.replace(source_detail, **updates)


def project_hole_datum_detail_for_axes(
    source_detail: PlateHoleDetail,
    length_readiness: HoleDatumReadiness,
    width_readiness: HoleDatumReadiness,
) -> tuple[PlateHoleDetail, tuple[str, ...]]:
    """Apply BOTH axis decisions, or REFUSE the pair and apply neither.

    `PlateHoleDetail` carries ONE `datum_origin` shared by its two axes. Two
    decisions that state different ends therefore cannot both be applied: the
    second would silently overwrite the first and mirror one axis's coordinates.
    This function applies the pair only when

      - both readiness results are ready,
      - each result is for the axis its argument names, and
      - the two governing decisions state the SAME datum end.

    On any other state it returns the ORIGINAL detail unchanged and the reasons
    the pair was refused. It builds no coordinate; a caller may later hand the
    projected detail to `resolve_hole_placement`, whose own checks are untouched.
    """
    if length_readiness.chain_axis != CHAIN_AXIS_LENGTH \
            or width_readiness.chain_axis != CHAIN_AXIS_WIDTH:
        return source_detail, (
            "the axis decisions were supplied for the wrong axes; expected "
            f"{CHAIN_AXIS_LENGTH!r} and {CHAIN_AXIS_WIDTH!r}.",
        )
    if not length_readiness.ready or not width_readiness.ready:
        return source_detail, (
            "both the length and width axis decisions must be ready before either can be "
            "applied to the shared datum origin.",
        )
    length_decision = length_readiness.governing
    width_decision = width_readiness.governing
    if length_decision is None or width_decision is None:
        return source_detail, ("a ready axis decision is missing its governing record.",)
    if length_decision.datum_end != width_decision.datum_end:
        return source_detail, (
            "the length and width axis decisions state different datum ends "
            f"({length_decision.datum_end!r} vs {width_decision.datum_end!r}); the source "
            "detail has one shared datum origin, so neither axis is applied.",
        )
    detail = project_hole_datum_detail(source_detail, length_readiness)
    detail = project_hole_datum_detail(detail, width_readiness)
    return detail, ()
