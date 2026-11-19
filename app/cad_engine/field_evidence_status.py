"""M31 — canonical field-evidence status vocabulary and translation.

This module is the single vocabulary M31 uses for an engineering field's evidence status:

    FACT
    DERIVED
    INFERENCE
    UNRESOLVED
    NOT_ESTABLISHED
    CONFLICTED
    ENGINEERING_APPROVAL_REQUIRED

It is deliberately pure: no I/O, no database, no PDF, no drawing.  The existing modules keep
their own vocabularies (component evidence, completeness categories, reconciliation states);
this module translates them into the M31 vocabulary and never promotes a conflicted field to a
decided one.

M31 HARD RULES
==============
1. ``CONFLICTED`` outranks every other non-decision status when a field has competing
   admitted readings.
2. A conflicted field is NOT decided.  It is never rendered as FACT or DERIVED, and it is
   never resolved by choosing one reading.
3. ``ENGINEERING_APPROVAL_REQUIRED`` is a decision-required marker, not an evidence value.
4. A missing value is ``NOT_ESTABLISHED``; it is never converted to zero, a default or an
   inferred value.
"""
from __future__ import annotations

from typing import Any, Iterable

__all__ = [
    "FACT",
    "DERIVED",
    "INFERENCE",
    "UNRESOLVED",
    "NOT_ESTABLISHED",
    "CONFLICTED",
    "ENGINEERING_APPROVAL_REQUIRED",
    "STATUSES",
    "DECIDED_STATUSES",
    "NON_DECIDED_STATUSES",
    "OBSERVED",
    "ASSUMED",
    "CONFIRMED",
    "USER_FACING_STATUSES",
    "validate_user_facing_status",
    "COMPONENT_CLASSIFICATION_MAP",
    "COMPONENT_STATUS_MAP",
    "COMPLETENESS_CLASSIFICATION_MAP",
    "RECONCILIATION_STATE_MAP",
    "validate_status",
    "translate_component_classification",
    "translate_component_status",
    "translate_completeness_classification",
    "translate_reconciliation_state",
    "resolve_status",
    "is_decided",
    "status_for_value",
]

FACT = "FACT"
DERIVED = "DERIVED"
INFERENCE = "INFERENCE"
UNRESOLVED = "UNRESOLVED"
NOT_ESTABLISHED = "NOT_ESTABLISHED"
CONFLICTED = "CONFLICTED"
ENGINEERING_APPROVAL_REQUIRED = "ENGINEERING_APPROVAL_REQUIRED"

STATUSES = (
    FACT,
    DERIVED,
    INFERENCE,
    UNRESOLVED,
    NOT_ESTABLISHED,
    CONFLICTED,
    ENGINEERING_APPROVAL_REQUIRED,
)

# ---------------------------------------------------------------------------
# M2.0 user-facing vocabulary
# ---------------------------------------------------------------------------
# The five statuses below are the user-facing evidence vocabulary introduced by
# M2.0.  They are deliberately separate from ``STATUSES`` so every existing
# consumer, validator and test keeps its current behaviour.  ``DERIVED`` and
# ``UNRESOLVED`` are shared with the legacy vocabulary; ``OBSERVED``, ``ASSUMED``
# and ``CONFIRMED`` are new.  ``FACT`` remains the legacy internal status and is
# never automatically ``CONFIRMED``: see ``app.cad_engine.evidence_vocabulary``.
OBSERVED = "OBSERVED"
ASSUMED = "ASSUMED"
CONFIRMED = "CONFIRMED"
USER_FACING_STATUSES = (OBSERVED, DERIVED, ASSUMED, UNRESOLVED, CONFIRMED)

#: Only these two statuses may be presented as a decided value.  INFERENCE and
#: ENGINEERING_APPROVAL_REQUIRED are explicitly not decided values.
DECIDED_STATUSES = frozenset({FACT, DERIVED})
NON_DECIDED_STATUSES = frozenset(STATUSES) - DECIDED_STATUSES

#: Component-evidence classifications (app/cad_engine/component_evidence.py).
COMPONENT_CLASSIFICATION_MAP = {
    "EXPLICITLY_SUPPORTED": FACT,
    "SUPPORTED_WITH_SCOPE_LIMITATION": FACT,
    "AMBIGUOUS_OR_CONFLICTED": CONFLICTED,
    "NOT_STATED": NOT_ESTABLISHED,
    "REQUIRES_ENGINEER_CONFIRMATION": ENGINEERING_APPROVAL_REQUIRED,
}

#: Component field status vocabulary (M17 component matrix).
COMPONENT_STATUS_MAP = {
    "A_PRINTED_FACT": FACT,
    "B_DERIVED": DERIVED,
    "C_OBSERVED_NOT_ASSIGNED": INFERENCE,
    "C_NOT_ESTABLISHED_IN_SOURCE": NOT_ESTABLISHED,
    "D_AMBIGUOUS_OBSERVATION": UNRESOLVED,
    "E_NOT_ESTABLISHED": NOT_ESTABLISHED,
    "CONFLICTED": CONFLICTED,
    "ENGINEERING_APPROVAL_REQUIRED": ENGINEERING_APPROVAL_REQUIRED,
}

#: M22/M23 completeness/decision classifications.
COMPLETENESS_CLASSIFICATION_MAP = {
    "FACT": FACT,
    "DERIVED": DERIVED,
    "INFERENCE": INFERENCE,
    "UNRESOLVED": UNRESOLVED,
    "NOT_ESTABLISHED": NOT_ESTABLISHED,
    "CONFLICTED": CONFLICTED,
    "ENGINEERING_APPROVAL_REQUIRED": ENGINEERING_APPROVAL_REQUIRED,
}

#: J68 reconciliation states.
RECONCILIATION_STATE_MAP = {
    "UNCITED": NOT_ESTABLISHED,
    "DIRECT": FACT,
    "DERIVED": DERIVED,
    "CONFLICTED": CONFLICTED,
    "HUMAN_RESOLVED": FACT,
}


def validate_status(value: Any) -> str:
    """Return a canonical status or raise a ``ValueError`` for an unknown one."""
    if not isinstance(value, str) or value not in STATUSES:
        raise ValueError(
            f"field status must be one of {list(STATUSES)} (got {value!r}).")
    return value


def validate_user_facing_status(value: Any) -> str:
    """Return one of the five M2.0 user-facing statuses."""
    if not isinstance(value, str) or value not in USER_FACING_STATUSES:
        raise ValueError(
            f"user-facing status must be one of {list(USER_FACING_STATUSES)} "
            f"(got {value!r}).")
    return value


def _translate(value: Any, mapping: dict[str, str], *, default: str | None) -> str | None:
    if value is None:
        return default
    if not isinstance(value, str):
        return default
    if value in mapping:
        return mapping[value]
    if value in STATUSES:
        return value
    return default


def translate_component_classification(
    value: Any, *, default: str | None = None,
) -> str | None:
    """Translate a component-evidence classification into the M31 vocabulary."""
    result = _translate(value, COMPONENT_CLASSIFICATION_MAP, default=default)
    return validate_status(result) if result is not None else None


def translate_component_status(
    value: Any, *, default: str | None = None,
) -> str | None:
    """Translate an M17 component-field status into the M31 vocabulary."""
    result = _translate(value, COMPONENT_STATUS_MAP, default=default)
    return validate_status(result) if result is not None else None


def translate_completeness_classification(
    value: Any, *, default: str | None = None,
) -> str | None:
    """Translate an M22/M23 completeness classification into the M31 vocabulary."""
    result = _translate(value, COMPLETENESS_CLASSIFICATION_MAP, default=default)
    return validate_status(result) if result is not None else None


def translate_reconciliation_state(
    value: Any, *, default: str | None = None,
) -> str | None:
    """Translate a J68 reconciliation state into the M31 vocabulary."""
    result = _translate(value, RECONCILIATION_STATE_MAP, default=default)
    return validate_status(result) if result is not None else None


def resolve_status(*values: Any) -> str:
    """Combine several status observations into the strongest M31 status.

    ``CONFLICTED`` outranks every other status.  A missing/ambiguous observation outranks a
    decided one, so a field is never promoted because one of several readings was printed.
    """
    normalized = {validate_status(value) for value in values if value is not None}
    if not normalized:
        return NOT_ESTABLISHED
    for status in (
            CONFLICTED,
            ENGINEERING_APPROVAL_REQUIRED,
            UNRESOLVED,
            NOT_ESTABLISHED,
            INFERENCE,
            DERIVED,
            FACT):
        if status in normalized:
            return status
    return NOT_ESTABLISHED


def is_decided(status: Any) -> bool:
    """True only for FACT and DERIVED."""
    return validate_status(status) in DECIDED_STATUSES


def _is_empty_value(value: Any) -> bool:
    """True for a value nobody could have read from a drawing (M2 re-audit F3).

    ``None``, blank or whitespace-only text, and empty lists, tuples, sets and
    mappings are empty.  ``0`` and ``False`` are *not*: a printed ``0`` or a flag set
    to false is a real value.
    """
    if value is None:
        return True
    if isinstance(value, str):
        return value.strip() == ""
    if isinstance(value, (list, tuple, set, frozenset, dict)):
        return len(value) == 0
    return False


def status_for_value(
    value: Any, *,
    stated_status: str | None = None,
    classification: str | None = None,
) -> str:
    """Conservative status for a field with a value and optional existing evidence.

    A recognised status/classification wins.  A supplied but unrecognised status or
    classification is **never** promoted to ``FACT`` merely because a value exists: the
    field is ``NOT_ESTABLISHED`` until the evidence class is known.  A value with no
    supplied status/classification keeps the legacy behaviour (``FACT`` when present,
    ``NOT_ESTABLISHED`` when absent), so existing callers that simply pass a value are
    unchanged.  An *empty* value (``None``, blank text, an empty container) is
    ``NOT_ESTABLISHED`` too (re-audit F3).  This helper never promotes an unknown status.
    """
    if stated_status:
        translated = translate_component_status(stated_status)
        if translated is not None:
            return translated
        # Do not let a recognised classification rescue an unrecognised status:
        # a supplied status that the vocabulary cannot interpret fails closed.
        return NOT_ESTABLISHED
    if classification:
        translated = translate_component_classification(classification)
        if translated is not None:
            return translated
        return NOT_ESTABLISHED
    return NOT_ESTABLISHED if _is_empty_value(value) else FACT
