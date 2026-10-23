"""J63F1 — THE WELD REQUIREMENT: what a source states about a weld, and nothing about where it is.

WHAT THIS IS
============
One frozen record of a weld REQUIREMENT that a source drawing states — its type, its size, its
treatment, and the source it was read from — plus one validator that refuses a requirement which
does not hold together. It is the vocabulary for a sentence such as sheet 008's own note,

    ALL WELDS 6 mm FWAR UNO

read as: a fillet weld, 6 mm, all round, as a DEFAULT ("unless noted otherwise"). Nothing here
performs I/O, reads a database, imports CadQuery, builds geometry or decides anything.

A REQUIREMENT IS NOT A LOCATION — STRUCTURALLY
==============================================
This record carries NO location, no length, no extent, no coordinate and no joint or face
reference, and that is enforced by construction rather than by comment: the fields below ARE the
whole record, so no caller can attach a position to one. `ALL WELDS 6 mm FWAR UNO` states a
weld's type, size and treatment as a default; it locates nothing, counts nothing and dimensions
nothing. WHERE a weld goes, HOW LONG it runs and WHICH FACES it joins are HUMAN DECISIONS that
this module neither makes nor represents — a located weld is a later milestone's contract, and it
has to be earned by a reviewed joint, not assumed here.

WHAT THIS IS NOT
================
  - It is NOT a weld SYMBOL and NOT a weld SOLID. Those assert a position and a shape; this
    record asserts neither and has no field that could express one.
  - It is NOT evidence that the weld was drawn. A caller may display the requirement as a
    source-attributed note (the drawing layer already prints such notes verbatim), and the
    drawing must say the weld is not located or modelled.
  - It does NOT invent a type, a size or a source. A type outside the supported vocabulary, a
    size that is not a real positive number or lies outside the drawing set's plausible fillet
    bounds, and a requirement carrying no named source are each REFUSED.

BOUNDS ARE REUSED, NEVER RESTATED
=================================
The plausible fillet bounds live in exactly one place — `app.validation.extraction_field_rules`
(`_MIN_WELD_MM`, `_MAX_WELD_MM`), the same module whose `check_weld_sizes` rule already judges a
reported weld size. They are imported here rather than re-declared, so the two can never drift.
"""
from __future__ import annotations

import dataclasses
from collections.abc import Mapping
from typing import Any

# The plausible fillet bounds, imported from their single home so code and rule cannot disagree.
# They are the module's own private constants; re-declaring them here would create a second,
# silently divergable copy, which is exactly what this import avoids.
from app.validation.extraction_field_rules import _MAX_WELD_MM, _MIN_WELD_MM

from app.cad_engine.source_address import (
    ADDRESS_DRAWING_ID,
    ADDRESS_PAGE_NUMBER,
    FEATURE_WELD,
    MATCH_PLAIN,
    MATCH_STRIP,
    MISSING_RECORDED_SKIPS,
    AddressRule,
    FeatureEvidence,
    SourceAddress,
    address_reasons,
)
__all__ = [
    "WELD_TYPE_FILLET",
    "SUPPORTED_WELD_TYPES",
    "MIN_WELD_SIZE_MM",
    "MAX_WELD_SIZE_MM",
    "WeldRequirement",
    "validate_weld_requirement",
    "weld_requirement_binding_reasons",
    "captured_weld_token",
]

#: The supported weld types. Closed on purpose, and currently one member: `fillet` is the only
#: type the source drawings evidence (`FWAR` — fillet weld all round). A second type has to be
#: added here deliberately, with its own evidence, rather than being accepted by accident.
WELD_TYPE_FILLET = "fillet"
SUPPORTED_WELD_TYPES: tuple[str, ...] = (WELD_TYPE_FILLET,)

#: The plausible fillet bounds, exposed for callers that want to state them — same values the
#: validation rule uses, imported rather than duplicated (see the module docstring).
MIN_WELD_SIZE_MM = _MIN_WELD_MM
MAX_WELD_SIZE_MM = _MAX_WELD_MM


def _text(value: Any) -> str | None:
    """A non-empty string, or None — whitespace-only is not a value."""
    return value if isinstance(value, str) and value.strip() else None


@dataclasses.dataclass(frozen=True)
class WeldRequirement:
    """A weld a source states, exactly as the source states it — a REQUIREMENT, not a location.

    Every field is a statement ABOUT the requirement (its type, size, treatment and the source
    it was read from). There is deliberately no field for where the weld is, how long it runs or
    which faces it joins: those are human decisions, and a record that could carry them would
    invite a caller to fill them in.

    `all_round` is the `FWAR` treatment (fillet weld all round). `default_scope` is the `UNO`
    qualifier ("unless noted otherwise") — it records that the requirement states a DEFAULT,
    which becomes specific only when a human identifies the joint it applies to.
    """
    weld_type: str
    size_mm: float
    all_round: bool
    default_scope: bool
    source_drawing: str | None = None
    source_page: int | None = None
    source_notes_block: str | None = None

    def address_evidence(self) -> FeatureEvidence:
        """The sheet this requirement was read from, tagged as a weld feature.

        Address only: it carries no type, size, treatment or location.
        """
        return FeatureEvidence(
            feature_kind=FEATURE_WELD,
            source_address=SourceAddress(
                drawing_id=self.source_drawing, page_number=self.source_page),
        )


def _number(value: Any, name: str) -> float:
    if value is None or isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{name} must be a real number (got {value!r}).")
    number = float(value)
    if number != number or number in (float("inf"), float("-inf")):
        raise ValueError(f"{name} must be finite, not NaN/infinite (got {value!r}).")
    return number


def _checked_type_and_size(weld_type: Any, size_mm: Any) -> tuple[str, float]:
    """A supported weld type and a size inside the drawing set's plausible fillet bounds.

    The ONE expression of this rule, used by BOTH `validate_weld_requirement` (for a requirement
    a source states) and `captured_weld_token` (for a weld a reading recorded). A second copy
    would be a second rule, and the two could drift apart.

    The bound constants are imported from `app.validation.extraction_field_rules`, never
    restated here. Raises `ValueError`, stating which part does not hold.
    """
    if _text(weld_type) is None or weld_type not in SUPPORTED_WELD_TYPES:
        raise ValueError(
            f"weld_type must be one of {list(SUPPORTED_WELD_TYPES)} (got {weld_type!r})."
        )

    size = _number(size_mm, "size_mm")
    if size <= 0:
        raise ValueError(f"size_mm must be positive (got {size_mm!r}).")
    if not (_MIN_WELD_MM <= size <= _MAX_WELD_MM):
        raise ValueError(
            f"size_mm {size} is outside the plausible fillet range "
            f"{_MIN_WELD_MM}-{_MAX_WELD_MM} mm; a value outside it is usually a dimension read "
            "as a weld size, and is never accepted as one here."
        )
    return weld_type, size


def captured_weld_token(connection: Any) -> str | None:
    """The assessed token for ONE connection's CAPTURED welds, or None when it records none.

    Built from the explicit entries a reading recorded — `welds[]`, each an object with a `type`
    and a `size_mm` — and from nothing else. This is the CAPTURE side of the comparison: what the
    reading says, never what the drawing states, and never a value derived from either.

    AN AMBIGUOUS OR MALFORMED ENTRY CONTRIBUTES NOTHING. An unsupported `type` and a `size_mm`
    the shape rule refuses are both SKIPPED — not coerced, not defaulted, not rounded into range —
    so a value nobody can read as a weld size is never presented as one. A reading that records no
    usable weld entry yields None, and the field then reads as no capture of a weld — which is a
    statement about the CAPTURE, never a claim that the weld does not exist.

    The token is `"<type> <size>"` (`size` printed without a trailing `.0`), distinct entries
    sorted and joined by `" + "`, so the comparison against a recorded expectation is one exact
    string and never an order-dependent one.
    """
    if not isinstance(connection, Mapping):
        return None
    tokens: set[str] = set()
    for weld in connection.get("welds") or ():
        if not isinstance(weld, Mapping):
            continue
        try:
            weld_type, size = _checked_type_and_size(weld.get("type"), weld.get("size_mm"))
        except (ValueError, TypeError):
            continue
        tokens.add(f"{weld_type} {size:g}")
    return " + ".join(sorted(tokens)) if tokens else None


#: This contract's address rules. Fail-open on a term neither side states, trim-only drawing
#: comparison, bare page equality — exactly the rule that existed before it was shared.
_ADDRESS_RULES = (
    AddressRule(ADDRESS_PAGE_NUMBER, ADDRESS_PAGE_NUMBER, MATCH_PLAIN,
                MISSING_RECORDED_SKIPS),
    AddressRule(ADDRESS_DRAWING_ID, ADDRESS_DRAWING_ID, MATCH_STRIP,
                MISSING_RECORDED_SKIPS),
)


def weld_requirement_binding_reasons(
    requirement: WeldRequirement,
    *,
    source_drawing_id: str | None,
    source_page: int | None,
) -> tuple[str, ...]:
    """Why a reviewed requirement does not bind to a connection's source address, or `()`.

    A requirement names the sheet it was read from. It is only relevant to a connection whose
    own recorded source address agrees: a requirement read from another drawing or page is a
    statement about a different sheet and is REFUSED rather than displayed on this one. When
    the connection records no drawing id or page, there is nothing to compare and no mismatch
    is claimed — the requirement's own named source still stands.

    This is a BINDING check only. It does not validate the requirement's shape (that is
    `validate_weld_requirement`) and it says nothing about where a weld is.
    """
    if not isinstance(requirement, WeldRequirement):
        raise TypeError(
            f"requirement must be a WeldRequirement (got {type(requirement).__name__})."
        )
    # WHICH RECORDED SOURCE this requirement belongs to. This contract's rules are the
    # fail-open ones it has always used: a term is compared only when BOTH sides state it.
    # The requirement's type, size and treatment are NOT checked here.
    mismatches = address_reasons(
        {
            ADDRESS_DRAWING_ID: requirement.source_drawing,
            ADDRESS_PAGE_NUMBER: requirement.source_page,
        },
        {
            ADDRESS_DRAWING_ID: source_drawing_id,
            ADDRESS_PAGE_NUMBER: source_page,
        },
        _ADDRESS_RULES,
    )
    reasons: list[str] = []
    if ADDRESS_PAGE_NUMBER in mismatches:
        reasons.append(
            f"the requirement cites page {requirement.source_page}, but this connection's "
            f"recorded source page is {source_page}."
        )
    if ADDRESS_DRAWING_ID in mismatches:
        reasons.append(
            f"the requirement cites drawing {requirement.source_drawing!r}, but this "
            f"connection's recorded source drawing is {source_drawing_id!r}."
        )
    return tuple(reasons)


def validate_weld_requirement(
    *,
    weld_type: Any,
    size_mm: Any,
    all_round: Any,
    default_scope: Any,
    source_drawing: Any,
    source_page: Any,
    source_notes_block: Any,
) -> None:
    """Refuse a weld requirement that does not hold together. Raises ValueError, stating why.

    These are the SHAPE and SANITY rules only: a supported type, a real positive size inside the
    drawing set's plausible fillet bounds, boolean treatment flags, and a NAMED SOURCE. What the
    requirement means for a particular joint — where it goes, how long it runs, which faces it
    joins — is a separate question this function does not answer and this record cannot carry.
    """
    weld_type, size = _checked_type_and_size(weld_type, size_mm)

    if not isinstance(all_round, bool):
        raise ValueError(f"all_round must be a boolean (got {all_round!r}).")
    if not isinstance(default_scope, bool):
        raise ValueError(f"default_scope must be a boolean (got {default_scope!r}).")

    drawing = _text(source_drawing)
    notes = _text(source_notes_block)
    if drawing is None and notes is None:
        raise ValueError(
            "a weld requirement must name its source — a drawing or the notes block it was read "
            "from; a requirement with no source is not recordable."
        )
    if source_page is not None:
        if drawing is None:
            raise ValueError("a source page was named without a source drawing.")
        if isinstance(source_page, bool) or not isinstance(source_page, int) or source_page < 1:
            raise ValueError(f"source_page must be a positive whole number (got {source_page!r}).")
