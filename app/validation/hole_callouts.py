"""J63I1 — THE PLATE HOLE CALL-OUT: hole evidence the extraction already holds, read honestly.

WHAT THIS IS
============
A reader over hole evidence a drawing ALREADY produced — the `bolts[].size` strings the vision
extraction records on a connection — that separates three very different things a bare string
can be, and reports what is established, what is ambiguous and what conflicts. It reads the
capture the pipeline already made; it calls no model, performs no I/O and builds no geometry.

WHY THE EVIDENCE IS IN `bolts[]`
================================
The extraction has no hole field: a drawing's `4 x 22` ends up as a connection's bolt entry with
`size` a HOLE call-out ("22mm holes", "Ø18mm holes", "18mm diameter holes") — or, just as often, a
bare number ("22") or a NOMINAL bolt ("M22"). `check_bolt_groups` already reports those as
`BOLT_SIZE_UNRECOGNISED`; this module reads them as what they are.

WHAT IS ESTABLISHED, AND WHAT IS NOT
====================================
  * A DIAMETER is established ONLY by an explicit hole call-out — a string that says holes /
    diameter / dia / Ø and states EXACTLY ONE number. A bare number is AMBIGUOUS (is it a hole, a
    bolt, a length?); an `M`-designation is a NOMINAL bolt, never a hole diameter (the repo's own
    rule); and a string with TWO numbers ("4 x 22mm holes", "6mm FW to 18mm holes") is AMBIGUOUS
    too, because which number is the diameter cannot be told from the string — and reading the
    count, or the weld size, as the diameter would be a silent lie.
  * A COUNT is NEVER established here. A hole call-out carries the drawing's bolt-GROUP quantity,
    and a bolt group is not a hole count: sheet 003's PL002 drawing shows FOUR holes while its
    capture records `quantity 2`. The quantity is preserved AS a bolt-group quantity and is never
    promoted to a hole count.
  * NO POSITION, SPACING OR PATTERN is ever produced. Those are not in this evidence, and nothing
    here infers them from count, symmetry, proximity or the plate's shape.

WHAT IT REFUSES TO DO: choose between conflicting call-outs. Where one plate's call-outs disagree
(PL008 reads 22 on most sheets and 18 on sheet 028), the evidence is CONFLICTING and no diameter is
offered — a human decides which the drawing means.
"""
from __future__ import annotations

import dataclasses
import re
from collections.abc import Sequence

__all__ = [
    "KIND_HOLE_DIAMETER", "KIND_NOMINAL_BOLT", "KIND_AMBIGUOUS", "KINDS",
    "STATUS_CAPTURED", "STATUS_MISSING", "STATUS_AMBIGUOUS", "STATUS_CONFLICTING", "STATUSES",
    "HOLE_MARKER_HINT", "NOMINAL_BOLT_HINT",
    "HoleCallout", "HoleEvidence", "read_hole_callout", "hole_evidence_for",
]

#: What a recorded bolt `size` string actually is. Closed on purpose.
KIND_HOLE_DIAMETER = "HOLE_DIAMETER"    # states holes/diameter/dia/Ø AND a number -> a diameter
KIND_NOMINAL_BOLT = "NOMINAL_BOLT"      # an `M`-designation — never a hole diameter
KIND_AMBIGUOUS = "AMBIGUOUS"            # a bare number, or anything else — no diameter is claimed
KINDS = (KIND_HOLE_DIAMETER, KIND_NOMINAL_BOLT, KIND_AMBIGUOUS)

#: The aggregation of every call-out for ONE member.
STATUS_CAPTURED = "CAPTURED"            # exactly one diameter is established
STATUS_MISSING = "MISSING"              # the member carries no hole call-out at all
STATUS_AMBIGUOUS = "AMBIGUOUS"          # call-outs exist but none states a diameter
STATUS_CONFLICTING = "CONFLICTING"      # call-outs state MORE THAN ONE diameter — a human decides
STATUSES = (STATUS_CAPTURED, STATUS_MISSING, STATUS_AMBIGUOUS, STATUS_CONFLICTING)

#: A string that names a HOLE (as opposed to a bolt or an unlabelled number).
HOLE_MARKER_HINT = re.compile(r"\bholes?\b|diameter|\bdia\b|Ø|ø", re.IGNORECASE)
#: A nominal bolt designation — the SAME rule `check_bolt_groups` already applies.
NOMINAL_BOLT_HINT = re.compile(r"^M\d{1,2}$", re.IGNORECASE)
_NUMBER_HINT = re.compile(r"\d+(?:\.\d+)?")


@dataclasses.dataclass(frozen=True)
class HoleCallout:
    """One connection's recorded hole/bolt string, read for what it is — evidence, not a guess.

    `verbatim` is the string exactly as the extraction recorded it; `diameter_mm` is the
    INTERPRETATION of it, set only for an explicit hole call-out. `recorded_quantity` is the
    drawing's BOLT-GROUP quantity, preserved as such — never a hole count.
    """
    verbatim: str
    kind: str
    diameter_mm: float | None
    recorded_quantity: int | None
    source_page: int
    source_detail: str | None
    source_members: tuple[str, ...]

    def __post_init__(self) -> None:
        if self.kind not in KINDS:
            raise ValueError(f"kind must be one of {list(KINDS)} (got {self.kind!r}).")
        if self.kind != KIND_HOLE_DIAMETER and self.diameter_mm is not None:
            raise ValueError("only a HOLE_DIAMETER call-out may carry a diameter.")


@dataclasses.dataclass(frozen=True)
class HoleEvidence:
    """Every call-out for ONE member, aggregated — with what that aggregate establishes."""
    mark: str
    callouts: tuple[HoleCallout, ...]
    diameters: frozenset
    status: str

    def __post_init__(self) -> None:
        if self.status not in STATUSES:
            raise ValueError(f"status must be one of {list(STATUSES)} (got {self.status!r}).")
        # The status and the diameters are ONE fact said twice: a record whose status contradicts
        # its own diameters is refused rather than left for `diameter_mm` to trip over.
        if self.status == STATUS_CAPTURED and len(self.diameters) != 1:
            raise ValueError(f"a CAPTURED record needs exactly one diameter (got "
                             f"{sorted(self.diameters)}).")
        if self.status == STATUS_CONFLICTING and len(self.diameters) < 2:
            raise ValueError(f"a CONFLICTING record needs two or more diameters (got "
                             f"{sorted(self.diameters)}).")
        if self.status == STATUS_AMBIGUOUS and not (self.callouts and not self.diameters):
            raise ValueError("an AMBIGUOUS record needs call-outs that state no diameter.")
        if self.status == STATUS_MISSING and (self.callouts or self.diameters):
            raise ValueError("a MISSING record carries no call-outs.")

    @property
    def diameter_mm(self) -> float | None:
        """The ONE established diameter, or None — never a choice between conflicting ones."""
        if self.status != STATUS_CAPTURED:
            return None
        return next(iter(self.diameters))


def read_hole_callout(size, quantity, *, source_page: int, source_detail=None,
                      source_members: Sequence[str] = ()) -> HoleCallout | None:
    """Read one recorded bolt `size` string as a hole call-out, or None when it is empty.

    An explicit hole marker plus a number states a DIAMETER. An `M`-designation is a NOMINAL
    BOLT. Everything else — a bare number, a hole word with no number — is AMBIGUOUS and claims
    no diameter. `quantity` is kept as the group's own quantity, never read as a hole count.
    """
    if size is None or not str(size).strip():
        return None
    verbatim = str(size).strip()
    group_quantity = quantity if isinstance(quantity, int) and not isinstance(quantity, bool) \
        else None
    common = dict(verbatim=verbatim, recorded_quantity=group_quantity, source_page=source_page,
                  source_detail=source_detail, source_members=tuple(source_members))

    if NOMINAL_BOLT_HINT.match(verbatim):
        return HoleCallout(kind=KIND_NOMINAL_BOLT, diameter_mm=None, **common)
    if HOLE_MARKER_HINT.search(verbatim):
        # Exactly ONE number states the diameter. Two numbers in one string ("4 x 22mm holes",
        # "2 No. 18mm dia holes", "6mm FW to 18mm holes") are a COUNT and a diameter, or a WELD
        # size and a diameter, with nothing in the string to say which is which — so no diameter
        # is claimed, rather than risk reading a count or a weld size as one.
        numbers = _NUMBER_HINT.findall(verbatim)
        if len(numbers) == 1 and float(numbers[0]) > 0:
            return HoleCallout(kind=KIND_HOLE_DIAMETER, diameter_mm=float(numbers[0]), **common)
        return HoleCallout(kind=KIND_AMBIGUOUS, diameter_mm=None, **common)
    return HoleCallout(kind=KIND_AMBIGUOUS, diameter_mm=None, **common)


def _sole_plate(page: dict, connection: dict) -> str | None:
    """The ONE plate this connection's hole call-out can belong to, or None.

    A hole call-out is the plate's, never the beam's — so a call-out is attributed only when the
    connection names EXACTLY ONE member the capture records as a plate. A connection carrying two
    plates (sheet 006's PL032 + PL008, say) says nothing about WHICH plate its holes belong to, so
    its call-out is attributed to neither: guessing between them would manufacture a conflict the
    drawing does not have."""
    by_mark = {m.get("mark"): m for m in (page.get("raw_members") or [])}
    plates = [mark for mark in (connection.get("connects_members") or [])
              if isinstance(mark, str) and (by_mark.get(mark) or {}).get("member_type") == "plate"]
    return plates[0] if len(plates) == 1 else None


def hole_evidence_for(pages: Sequence[dict], mark: str) -> HoleEvidence:
    """Every hole call-out the capture records FOR ONE member, and what the aggregate establishes.

    A call-out is attributed to a member only when the connection it sits on names EXACTLY ONE
    plate, and that plate is `mark`. One established diameter -> CAPTURED; more than one ->
    CONFLICTING (never a choice); call-outs that state none -> AMBIGUOUS; no call-out at all ->
    MISSING. Inputs are never mutated.
    """
    callouts: list[HoleCallout] = []
    for page in pages:
        for connection in page.get("raw_connections") or []:
            sole = _sole_plate(page, connection)
            if sole != mark:
                continue
            for bolt in connection.get("bolts") or []:
                if not isinstance(bolt, dict):
                    continue
                callout = read_hole_callout(
                    bolt.get("size"), bolt.get("quantity"), source_page=page.get("page_number"),
                    source_detail=connection.get("detail_reference"), source_members=(sole,))
                if callout is not None:
                    callouts.append(callout)

    diameters = frozenset(c.diameter_mm for c in callouts if c.kind == KIND_HOLE_DIAMETER)
    if not callouts:
        status = STATUS_MISSING
    elif len(diameters) > 1:
        status = STATUS_CONFLICTING
    elif len(diameters) == 1:
        status = STATUS_CAPTURED
    else:
        status = STATUS_AMBIGUOUS
    return HoleEvidence(mark=mark, callouts=tuple(callouts), diameters=diameters, status=status)
