"""M2.0 — user-facing evidence vocabulary and named-person confirmation.

The repository's existing evidence modules use an internal status vocabulary
(``FACT``, ``DERIVED``, ``INFERENCE``, ``UNRESOLVED``, ``NOT_ESTABLISHED``,
``CONFLICTED``, ``ENGINEERING_APPROVAL_REQUIRED``).  Those statuses remain the
backward-compatible internal vocabulary.  This module adds the five user-facing
statuses required by the M2 product rules:

    OBSERVED   recorded from an identifiable source, not yet confirmed
    DERIVED    calculated from established inputs using a traceable method
    ASSUMED    applied under an identified rule, with citation and visible flag
    UNRESOLVED missing, ambiguous, conflicted or awaiting a decision
    CONFIRMED  explicitly confirmed by a named, authorised person

Hard rules implemented here
===========================
1. Legacy ``FACT`` is *source-supported*, not confirmed.  It maps to
   ``OBSERVED`` unless a valid :class:`ConfirmationRecord` is attached.
2. ``CONFIRMED`` requires a valid confirmation record with a named person,
   role, date and source.  A record without verified authority never produces
   ``CONFIRMED``.
3. AI extraction is observation, never confirmation.
4. Assumptions require a rule ID, source citation and visible drawing flag.
5. Conflicted and missing values remain blocked/missing; they are represented
   as ``UNRESOLVED`` with a reason and a ``blocked`` flag.
6. Capturing an observation, question or fabricator interpretation does not
   require engineer approval.  Formal fabrication approval remains a separate
   release gate and is not modelled as an evidence status here.

Trust boundary
==============
Confirmation authority is an **in-process** trust boundary.  A valid record
carries a private seal (a keyed digest of its own content) that only the
verifier-backed path in
``human_decision.confirmation_from_decision`` (production) or the explicitly
synthetic test helper under ``tests/`` can attach.  The production verifier
``UnavailableProjectRoleVerifier`` cannot mint the token because
``PROJECT_ROLE_AUTHORITY_ESTABLISHED`` is ``False``, so production confirmations
remain invalid and the field remains ``UNRESOLVED``.  A real project-role
registry is still unbuilt.  Cross-process or persisted-record forgery is not
solved here and is a known limitation.

This module is pure: no I/O, database, PDF, drawing or deployment.
"""
from __future__ import annotations

import dataclasses
import datetime
import hashlib
import hmac
import re
import secrets
from typing import Any, Mapping

from app.cad_engine.field_evidence_status import (
    ASSUMED,
    CONFIRMED,
    CONFLICTED,
    DERIVED,
    ENGINEERING_APPROVAL_REQUIRED,
    FACT,
    INFERENCE,
    NOT_ESTABLISHED,
    OBSERVED,
    UNRESOLVED,
    USER_FACING_STATUSES,
)

__all__ = [
    "OBSERVED",
    "DERIVED",
    "ASSUMED",
    "UNRESOLVED",
    "CONFIRMED",
    "USER_FACING_STATUSES",
    "CONFIRMABLE_ROLES",
    "TRUSTED_IDENTITY_STATUSES",
    "EvidenceRuleViolation",
    "ConfirmationRefused",
    "ConfirmationRecord",
    "Assumption",
    "ObservationRecord",
    "EvidenceDisposition",
    "validate_user_facing_status",
    "legacy_to_user_facing",
    "promotion_to_user_facing",
    "PROMOTION_PROMOTED_FACT",
    "PROMOTION_PROMOTED_DERIVED",
    "PROMOTION_CANDIDATE",
    "PROMOTION_REQUIRES_APPROVAL",
    "PROMOTION_FABRICATOR_DECISION",
    "PROMOTION_BLOCKED_CONFLICT",
    "PROMOTION_BLOCKED_PREFIX",
    "is_valid_confirmation",
    "is_valid_assumption",
    "confirmation_values_match",
    "EVIDENCE_STATUS_NAMESPACE",
    "qualified_evidence_status",
    "parse_qualified_evidence_status",
]

#: The five user-facing statuses are defined once in
#: :mod:`app.cad_engine.field_evidence_status` and re-exported here.  ``DERIVED``
#: and ``UNRESOLVED`` are shared with the legacy internal vocabulary;
#: ``OBSERVED``/``ASSUMED``/``CONFIRMED`` are new.  Re-exporting the same objects
#: keeps the two modules from drifting.

#: Roles that can confirm a field.  The role string is recorded verbatim; it is
#: never proof of authority on its own.
CONFIRMABLE_ROLES = frozenset({
    "FABRICATOR",
    "ENGINEER",
    "DESIGNER",
    "PROJECT_OWNER",
})

#: Identity statuses that may support a valid confirmation.  An unverified
#: external respondent or a missing identity cannot produce ``CONFIRMED``.
TRUSTED_IDENTITY_STATUSES = frozenset({
    "AUTHENTICATED_WORKSPACE_MEMBER",
    "LOCAL_OWNER",
})

#: Promotion decision strings mirrored from ``evidence_promotion`` without
#: importing it (that module imports this one).  A test pins the values.
PROMOTION_PROMOTED_FACT = "PROMOTED_FACT"
PROMOTION_PROMOTED_DERIVED = "PROMOTED_DERIVED"
PROMOTION_CANDIDATE = "CANDIDATE"
PROMOTION_REQUIRES_APPROVAL = "REQUIRES_APPROVAL"
PROMOTION_FABRICATOR_DECISION = "FABRICATOR_DECISION"
PROMOTION_BLOCKED_CONFLICT = "BLOCKED_CONFLICT"
PROMOTION_BLOCKED_PREFIX = "BLOCKED_"

#: Candidate source statuses that are genuine source/AI observations.  These may
#: be presented as OBSERVED (not confirmed).  Everything else that reaches a
#: promotion CANDIDATE decision is resolved conservatively below.
_CANDIDATE_OBSERVATION_STATUSES = frozenset({
    "OBSERVED",
    "CANDIDATE",
    "PRINTED_REQUIREMENT",
    "COMPONENT_EVIDENCE_AVAILABLE",
    "REVIEW_SUPPORTED",
})
_CANDIDATE_ASSUMPTION_STATUSES = frozenset({
    "ASSUMED",
    "INFERENCE",
    "INFERENCE_ONLY",
})
_CANDIDATE_APPROVAL_STATUSES = frozenset({
    "REQUIRES_APPROVAL",
    "ENGINEERING_APPROVAL_REQUIRED",
})
_CANDIDATE_CONFIRMED_STATUSES = frozenset({"CONFIRMED"})
_CANDIDATE_UNRESOLVED_STATUSES = frozenset({
    "UNRESOLVED",
    "NOT_ESTABLISHED",
    "UNRESOLVED_UNREADABLE",
    "D_AMBIGUOUS_OBSERVATION",
    "AMBIGUOUS",
    "AMBIGUOUS_AT_DETAIL_LEVEL",
    "PRINTED_PARTIAL",
    "INCOMPLETE",
    "PARTIAL_COMPONENT_EVIDENCE",
    "PARTIAL",
    "GLOBAL_PATTERN_PRESENT_NOT_ENTITY_BOUND",
    "PROMOTED_DERIVED",
})
#: Candidate reasons that describe a genuine source/AI observation rather than
#: ambiguity, absence or an approval requirement.
_CANDIDATE_OBSERVATION_REASONS = frozenset({
    "R1_AUTHORITY_MISSING",
    "R8_AI_REQUIRES_REVIEW",
})
#: Candidate reasons that describe ambiguity, absence, a label-only location or
#: another unresolved condition, even when the source status itself looks tame.
_CANDIDATE_UNRESOLVED_REASONS = frozenset({
    "R7_NOT_ESTABLISHED",
    "R4_M37_AMBIGUOUS",
    "R4_DETAIL_LABEL_ONLY",
    "R4_UNRECOGNISED_M36_STATUS",
    "R5_ARCHITECTURAL_MEMBER_NOT_STRUCTURAL_AUTHORITY",
    "R5_EXTENT_POLICY_UNRESOLVED",
})


def _no_seal() -> None:
    """Reconstruction hook: a copied/pickled seal is dropped, never carried over."""
    return None


#: Per-process secret.  Never exported, logged or serialised.
_SEAL_KEY = secrets.token_bytes(32)


class _AuthoritySeal:
    """Opaque in-process proof that authority was verified by the trusted path.

    The seal is a keyed digest (HMAC-SHA256 under a per-process secret) over the
    *content* of the record it is attached to, so it vouches for exactly those
    values.  ``dataclasses.replace`` or any other copy that changes a field leaves
    the old seal attached but no longer matching, and the record becomes
    untrusted.  The only production code allowed to issue a seal is the
    verifier-backed confirmation path in
    ``app.cad_engine.human_decision.confirmation_from_decision``.  Tests use the
    explicitly synthetic helper in ``tests/confirmation_test_support.py``.

    A process that can import the private ``_issue_seal`` can still mint a seal
    in-process; that residual limitation is documented in the module docstring.
    Deep copies and pickles drop the seal (the record becomes untrusted); the
    seal is not a cross-process or persistence credential.
    """

    __slots__ = ("_digest",)

    def __init__(self, digest: bytes) -> None:
        self._digest = digest

    def __repr__(self) -> str:  # pragma: no cover - defensive readability
        return "<SteelSpec authority seal>"

    def __reduce__(self):  # deepcopy / pickle lose the seal on purpose
        return (_no_seal, ())


def _value_part(value: Any) -> tuple[str, str]:
    return (type(value).__qualname__, repr(value))


def _seal_digest(kind: str, parts: tuple[Any, ...]) -> bytes:
    payload = repr((kind,) + tuple(parts)).encode("utf-8")
    return hmac.new(_SEAL_KEY, payload, hashlib.sha256).digest()


def _issue_seal(kind: str, parts: tuple[Any, ...]) -> _AuthoritySeal:
    """Issue a seal for ``parts``.  Private: only the trusted path may call this."""
    return _AuthoritySeal(_seal_digest(kind, parts))


def _seal_is_valid(seal: object, kind: str, parts: tuple[Any, ...]) -> bool:
    if not isinstance(seal, _AuthoritySeal):
        return False
    return hmac.compare_digest(seal._digest, _seal_digest(kind, parts))


_CONFIRMATION_SEAL_KIND = "confirmation-record"


class EvidenceRuleViolation(ValueError):
    """Raised when a caller asks the vocabulary to assert something it cannot."""


class ConfirmationRefused(EvidenceRuleViolation):
    """Raised when a confirmation record is not valid for ``CONFIRMED``."""


def _text(value: Any) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def _valid_datetime_text(value: Any) -> bool:
    text = _text(value)
    if not text:
        return False
    try:
        datetime.datetime.fromisoformat(text.replace("Z", "+00:00"))
        return True
    except ValueError:
        pass
    try:
        datetime.date.fromisoformat(text)
        return True
    except ValueError:
        return False


@dataclasses.dataclass(frozen=True)
class ConfirmationRecord:
    """A named person's confirmation of one field value.

    The record is *evidence of a response*, not an approval.  ``valid`` is true
    only when the person is named, the role is confirmable, the date and source
    are present, the identity status is trusted, the value is not ``None``, the
    record is bound to a project and entity, and a trusted authority token was
    issued by the verifier-backed path.  ``authority_verified`` must never be
    set from a caller-supplied role or a document flag alone.

    ``project_id`` and ``entity_id`` are required: a confirmation is valid only
    for the exact project and entity it was issued for.  The opaque
    ``_authority_token`` is attached only by
    :func:`app.cad_engine.human_decision.confirmation_from_decision` (production)
    or the explicit test-only helper under ``tests/``.  A hand-built
    ``ConfirmationRecord(authority_verified=True, ...)`` is therefore invalid.
    """

    field: str
    value: Any
    confirmed_by: str
    role: str
    confirmed_on: str
    source_reference: str
    project_id: str
    entity_id: str
    authority_reference: str | None = None
    authority_verified: bool = False
    authority_basis: str = "NONE"
    identity_status: str = "NOT_RECORDED"
    note: str | None = None
    _authority_token: object | None = dataclasses.field(
        default=None, repr=False, compare=False)

    def __post_init__(self) -> None:
        for name in ("field", "confirmed_by", "role", "confirmed_on",
                     "source_reference", "project_id", "entity_id"):
            if not _text(getattr(self, name)):
                raise ConfirmationRefused(
                    f"CONFIRMATION_{name.upper()}_REQUIRED",
                    f"a confirmation record needs a non-empty {name}.")
        if self.role not in CONFIRMABLE_ROLES:
            raise ConfirmationRefused(
                "CONFIRMATION_ROLE_INVALID",
                f"role must be one of {sorted(CONFIRMABLE_ROLES)} "
                f"(got {self.role!r}).")
        if not _valid_datetime_text(self.confirmed_on):
            raise ConfirmationRefused(
                "CONFIRMATION_DATE_INVALID",
                "confirmed_on must be an ISO date or datetime.")
        if not isinstance(self.authority_verified, bool):
            raise ConfirmationRefused(
                "CONFIRMATION_AUTHORITY_FLAG_INVALID",
                "authority_verified must be a bool.")
        if self.authority_verified:
            if not _text(self.authority_reference):
                raise ConfirmationRefused(
                    "CONFIRMATION_AUTHORITY_REFERENCE_REQUIRED",
                    "a verified confirmation needs an authority reference.")
            basis = _text(self.authority_basis)
            if not basis or basis.casefold() == "none":
                raise ConfirmationRefused(
                    "CONFIRMATION_AUTHORITY_BASIS_REQUIRED",
                    "a verified confirmation needs an authority basis.")

    def _content_parts(self) -> tuple[Any, ...]:
        return (
            self.field, _value_part(self.value), self.confirmed_by, self.role,
            self.confirmed_on, self.source_reference, self.project_id,
            self.entity_id, self.authority_reference, self.authority_verified,
            self.authority_basis, self.identity_status, self.note)

    @property
    def authority_trusted(self) -> bool:
        """True only when a seal issued for exactly this content is attached."""
        return _seal_is_valid(
            self._authority_token, _CONFIRMATION_SEAL_KIND,
            self._content_parts())

    @property
    def invalid_reasons(self) -> tuple[str, ...]:
        reasons: list[str] = []
        if self.value is None:
            reasons.append("CONFIRMATION_VALUE_MISSING")
        if not self.authority_verified:
            reasons.append("AUTHORITY_NOT_VERIFIED")
        if not _text(self.authority_reference):
            reasons.append("AUTHORITY_REFERENCE_MISSING")
        basis = _text(self.authority_basis)
        if not basis or basis.casefold() == "none":
            reasons.append("AUTHORITY_BASIS_MISSING")
        if not self.authority_trusted:
            reasons.append("AUTHORITY_NOT_TRUSTED")
        if self.identity_status not in TRUSTED_IDENTITY_STATUSES:
            reasons.append("IDENTITY_NOT_TRUSTED")
        if not _valid_datetime_text(self.confirmed_on):
            reasons.append("CONFIRMATION_DATE_INVALID")
        if not _text(self.source_reference):
            reasons.append("SOURCE_REFERENCE_MISSING")
        if self.role not in CONFIRMABLE_ROLES:
            reasons.append("ROLE_NOT_CONFIRMABLE")
        return tuple(reasons)

    @property
    def valid(self) -> bool:
        """True only for a named, trusted, verified, dated and sourced record.

        A record with ``value=None`` is invalid: a confirmation must name the
        value it confirms, never act as a wildcard.
        """
        return not self.invalid_reasons

    def assert_valid(self) -> "ConfirmationRecord":
        if not self.valid:
            raise ConfirmationRefused(
                "CONFIRMATION_RECORD_INVALID",
                "the confirmation record is not valid: " +
                ", ".join(self.invalid_reasons))
        return self

    def as_mapping(self) -> dict[str, Any]:
        return {
            "field": self.field,
            "value": self.value,
            "confirmed_by": self.confirmed_by,
            "role": self.role,
            "confirmed_on": self.confirmed_on,
            "source_reference": self.source_reference,
            "project_id": self.project_id,
            "entity_id": self.entity_id,
            "authority_reference": self.authority_reference,
            "authority_verified": self.authority_verified,
            "authority_basis": self.authority_basis,
            "authority_trusted": self.authority_trusted,
            "identity_status": self.identity_status,
            "note": self.note,
            "valid": self.valid,
            "invalid_reasons": list(self.invalid_reasons),
        }


def _seal_confirmation(record: "ConfirmationRecord") -> "ConfirmationRecord":
    """Return ``record`` carrying a seal for its exact content (trusted path only)."""
    return dataclasses.replace(
        record,
        _authority_token=_issue_seal(
            _CONFIRMATION_SEAL_KIND, record._content_parts()))


@dataclasses.dataclass(frozen=True)
class Assumption:
    """A rule-based assumption with the three elements the product rules require."""

    rule_id: str
    source_citation: str
    drawing_flag: str
    note: str | None = None

    def __post_init__(self) -> None:
        for name in ("rule_id", "source_citation", "drawing_flag"):
            if not _text(getattr(self, name)):
                raise EvidenceRuleViolation(
                    f"ASSUMPTION_{name.upper()}_REQUIRED",
                    f"an assumption needs a non-empty {name}.")
        if not self.drawing_flag.strip():
            raise EvidenceRuleViolation(
                "ASSUMPTION_FLAG_REQUIRED",
                "an assumption needs a visible drawing flag.")

    @classmethod
    def from_assumed_value(cls, value: Any) -> "Assumption":
        """Adapt a ``detailer_practice.AssumedValue`` without importing it.

        Duck typing keeps this vocabulary module free of the practice layer while
        preserving the rule ID, citation and visible flag already held there.
        """
        flag = getattr(value, "drawing_text", None)
        flag_text = flag() if callable(flag) else getattr(value, "drawing_flag", None)
        note = getattr(value, "note_text", None)
        return cls(
            rule_id=str(getattr(value, "rule_id", "") or ""),
            source_citation=str(getattr(value, "source_citation", "") or ""),
            drawing_flag=str(flag_text or ""),
            note=str(note() if callable(note) else (note or "")) or None)

    @property
    def valid(self) -> bool:
        return bool(self.rule_id and self.source_citation and self.drawing_flag)

    def as_mapping(self) -> dict[str, Any]:
        return {
            "rule_id": self.rule_id,
            "source_citation": self.source_citation,
            "drawing_flag": self.drawing_flag,
            "note": self.note,
            "valid": self.valid,
        }


@dataclasses.dataclass(frozen=True)
class ObservationRecord:
    """A captured observation, question or fabricator interpretation.

    Capture never requires engineer approval.  The record is deliberately
    ``OBSERVED`` regardless of whether a formal approval later exists.

    ``status == OBSERVED`` here means **captured**, not “the field value is
    sourced”.  ``source_reference``, ``captured_by`` and ``captured_on`` are
    optional; a question or a proposed resolution is a valid capture with no
    established field value.  Consumers must not read this status as evidence
    that the geometry value is established.
    """

    field: str
    value: Any
    source_reference: str | None = None
    captured_by: str | None = None
    captured_on: str | None = None
    interpretation: str | None = None
    question: str | None = None
    proposed_resolution: str | None = None
    approval_required: bool = False

    def __post_init__(self) -> None:
        if not _text(self.field):
            raise EvidenceRuleViolation(
                "OBSERVATION_FIELD_REQUIRED", "an observation needs a field.")
        if self.approval_required:
            raise EvidenceRuleViolation(
                "OBSERVATION_APPROVAL_NOT_REQUIRED",
                "capturing an observation never requires engineer approval.")

    @property
    def status(self) -> str:
        return OBSERVED

    def as_mapping(self) -> dict[str, Any]:
        return {
            "field": self.field,
            "value": self.value,
            "source_reference": self.source_reference,
            "captured_by": self.captured_by,
            "captured_on": self.captured_on,
            "interpretation": self.interpretation,
            "question": self.question,
            "proposed_resolution": self.proposed_resolution,
            "status": self.status,
            "approval_required": False,
        }


@dataclasses.dataclass(frozen=True)
class EvidenceDisposition:
    """The user-facing status plus the safety flags a renderer/consumer needs."""

    status: str
    legacy_status: str | None = None
    blocked: bool = False
    requires_approval: bool = False
    reason: str | None = None
    confirmation: ConfirmationRecord | None = None
    assumption: Assumption | None = None

    def __post_init__(self) -> None:
        validate_user_facing_status(self.status)
        if self.status == CONFIRMED:
            if not is_valid_confirmation(self.confirmation):
                raise ConfirmationRefused(
                    "CONFIRMED_WITHOUT_VALID_RECORD",
                    "CONFIRMED requires a valid confirmation record.")
            if self.blocked:
                raise EvidenceRuleViolation(
                    "CONFIRMED_CANNOT_BE_BLOCKED",
                    "a confirmed value cannot also be blocked.")
        if self.status == ASSUMED:
            if not is_valid_assumption(self.assumption):
                raise EvidenceRuleViolation(
                    "ASSUMED_WITHOUT_RULE",
                    "ASSUMED requires a rule ID, source citation and drawing flag.")

    def as_mapping(self) -> dict[str, Any]:
        return {
            "status": self.status,
            "legacy_status": self.legacy_status,
            "blocked": self.blocked,
            "requires_approval": self.requires_approval,
            "reason": self.reason,
            "confirmation": (
                self.confirmation.as_mapping() if self.confirmation else None),
            "assumption": (
                self.assumption.as_mapping() if self.assumption else None),
        }


def is_valid_confirmation(record: Any) -> bool:
    """True only for a real, trusted :class:`ConfirmationRecord`.

    Any other object is refused, however it describes itself.  A different record
    type that happens to expose a ``valid`` attribute (an engineer-approval
    ``AuthoritySupport``, a reviewer's identity-match decision, a duck-typed
    stand-in) is a different kind of authority and must not produce ``CONFIRMED``.
    """
    return isinstance(record, ConfirmationRecord) and record.valid


def is_valid_assumption(record: Any) -> bool:
    """True only for a real, complete :class:`Assumption` (same reasoning)."""
    return isinstance(record, Assumption) and record.valid


def confirmation_values_match(confirmed: Any, claimed: Any) -> bool:
    """Type-strict equality for a confirmation value against a field value.

    Python equality says ``True == 1`` and ``1 == 1.0``.  A person who confirmed a
    flag (``True``) did not confirm a count of ``1``, and the reverse.  Rules:

    * ``bool`` equals only ``bool``; a bool never equals a number or text;
    * ``int`` and ``float`` compare by numeric value (a confirmed 12 and a field of
      12.0 are the same size), but ``nan`` never matches anything;
    * text equals only identical text (no stripping or case folding);
    * lists, tuples and mappings match element by element with these same rules, and
      only against the same kind of container;
    * ``None`` matches only ``None`` (callers still refuse a ``None`` confirmation);
    * any other type matches only the same type and ``==``.
    """
    if isinstance(confirmed, bool) or isinstance(claimed, bool):
        return (isinstance(confirmed, bool) and isinstance(claimed, bool)
                and confirmed is claimed)
    numbers = (int, float)
    if isinstance(confirmed, numbers) or isinstance(claimed, numbers):
        return (isinstance(confirmed, numbers) and isinstance(claimed, numbers)
                and confirmed == claimed)
    if isinstance(confirmed, str) or isinstance(claimed, str):
        return (isinstance(confirmed, str) and isinstance(claimed, str)
                and confirmed == claimed)
    if confirmed is None or claimed is None:
        return confirmed is None and claimed is None
    if isinstance(confirmed, (list, tuple)) or isinstance(claimed, (list, tuple)):
        return (type(confirmed) is type(claimed)
                and len(confirmed) == len(claimed)
                and all(confirmation_values_match(a, b)
                        for a, b in zip(confirmed, claimed)))
    if isinstance(confirmed, Mapping) or isinstance(claimed, Mapping):
        return (isinstance(confirmed, Mapping) and isinstance(claimed, Mapping)
                and set(confirmed) == set(claimed)
                and all(confirmation_values_match(confirmed[k], claimed[k])
                        for k in confirmed))
    return type(confirmed) is type(claimed) and confirmed == claimed


#: Namespace for an evidence status that leaves its own layer as text (stored,
#: logged or sent).  The five bare words are layer-local labels: other modules use
#: ``CONFIRMED`` for "a reviewer accepted this match" or "a library rule row is
#: confirmed", and ``OBSERVED`` for "read from the drawing".  A qualified status is
#: a LABEL, never a credential: ``CONFIRMED`` still needs a valid sealed
#: :class:`ConfirmationRecord`, and ``legacy_to_user_facing`` does not accept a
#: qualified string as an input status.
EVIDENCE_STATUS_NAMESPACE = "evidence.v1"


def qualified_evidence_status(status: Any) -> str:
    """``"evidence.v1:CONFIRMED"`` for one of the five statuses; refuses anything else."""
    return f"{EVIDENCE_STATUS_NAMESPACE}:{validate_user_facing_status(status)}"


def parse_qualified_evidence_status(text: Any) -> str:
    """Return the bare status from a qualified one; a bare or foreign string is refused."""
    prefix = f"{EVIDENCE_STATUS_NAMESPACE}:"
    if not isinstance(text, str) or not text.startswith(prefix):
        raise ValueError(
            f"an evidence status must be written {prefix}<STATUS> (got {text!r}); "
            "a bare status belongs to whichever module wrote it.")
    return validate_user_facing_status(text[len(prefix):])


def validate_user_facing_status(value: Any) -> str:
    if not isinstance(value, str) or value not in USER_FACING_STATUSES:
        raise ValueError(
            f"user-facing evidence status must be one of "
            f"{list(USER_FACING_STATUSES)} (got {value!r}).")
    return value


def _disposition(
    status: str, legacy_status: str | None, *, blocked: bool = False,
    requires_approval: bool = False, reason: str | None = None,
    confirmation: ConfirmationRecord | None = None,
    assumption: Assumption | None = None,
) -> EvidenceDisposition:
    return EvidenceDisposition(
        status=status, legacy_status=legacy_status, blocked=blocked,
        requires_approval=requires_approval, reason=reason,
        confirmation=confirmation, assumption=assumption)


def legacy_to_user_facing(
    legacy_status: Any, *,
    source_present: bool | None = None,
    value_present: bool | None = None,
    confirmation: ConfirmationRecord | None = None,
    assumption: Assumption | None = None,
    calculation_present: bool | None = None,
    reason: str | None = None,
    conflict_id: str | None = None,
) -> EvidenceDisposition:
    """Map a legacy status to the five-status vocabulary without over-promoting.

    ``source_present``/``calculation_present``/``value_present`` are explicit
    because the legacy status alone does not prove provenance.  Omitted means
    *not present*, never an implied default: a legacy ``FACT`` with no source is
    not observed and is not confirmed; it is unresolved and blocked.  A legacy
    ``FACT`` with a valid confirmation is confirmed; otherwise it is observed
    only when source and value are both explicitly present.
    """
    status = str(legacy_status or "").upper()

    if status == CONFIRMED:
        if is_valid_confirmation(confirmation):
            return _disposition(CONFIRMED, status, confirmation=confirmation,
                                reason=reason or "CONFIRMED_BY_NAMED_PERSON")
        return _disposition(
            UNRESOLVED, status, blocked=True,
            reason=reason or "CONFIRMED_WITHOUT_VALID_RECORD")

    if status == OBSERVED:
        if source_present is not True:
            return _disposition(
                UNRESOLVED, status, blocked=True,
                reason=reason or "OBSERVATION_WITHOUT_SOURCE")
        if value_present is not True:
            return _disposition(
                UNRESOLVED, status, blocked=True,
                reason=reason or "OBSERVATION_WITHOUT_VALUE")
        return _disposition(OBSERVED, status,
                            reason=reason or "OBSERVED_FROM_SOURCE")

    if status == ASSUMED:
        if is_valid_assumption(assumption):
            return _disposition(ASSUMED, status, assumption=assumption,
                                requires_approval=True,
                                reason=reason or "ASSUMED_RULE_APPLIED")
        return _disposition(
            UNRESOLVED, status, blocked=True,
            reason=reason or "ASSUMPTION_WITHOUT_RULE_ID_SOURCE_OR_FLAG")

    if status == FACT:
        if confirmation is not None:
            if is_valid_confirmation(confirmation):
                # A confirmed value still needs the legacy field value to be
                # explicitly present; omission is missing, never implied.
                if value_present is not True:
                    return _disposition(
                        UNRESOLVED, status, blocked=True,
                        reason=reason or "VALUE_MISSING")
                return _disposition(CONFIRMED, status, confirmation=confirmation,
                                    reason=reason or "CONFIRMED_BY_NAMED_PERSON")
            return _disposition(
                UNRESOLVED, status, blocked=True,
                reason=reason or "CONFIRMATION_RECORD_INVALID")
        if source_present is not True:
            return _disposition(
                UNRESOLVED, status, blocked=True,
                reason=reason or "FACT_WITHOUT_SOURCE")
        if value_present is not True:
            return _disposition(
                UNRESOLVED, status, blocked=True,
                reason=reason or "VALUE_MISSING")
        return _disposition(OBSERVED, status,
                            reason=reason or "SOURCE_SUPPORTED_NOT_CONFIRMED")

    if status == DERIVED:
        if source_present is not True:
            return _disposition(
                UNRESOLVED, status, blocked=True,
                reason=reason or "DERIVED_WITHOUT_SOURCE")
        if calculation_present is not True:
            return _disposition(
                UNRESOLVED, status, blocked=True,
                reason=reason or "DERIVED_WITHOUT_CALCULATION")
        return _disposition(DERIVED, status,
                            reason=reason or "DERIVED_WITH_TRACEABLE_METHOD")

    if status == INFERENCE:
        if is_valid_assumption(assumption):
            return _disposition(ASSUMED, status, assumption=assumption,
                                requires_approval=True,
                                reason=reason or "RULE_BACKED_INFERENCE")
        return _disposition(
            UNRESOLVED, status,
            reason=reason or "INFERENCE_NOT_RULE_BACKED")

    if status == UNRESOLVED:
        return _disposition(UNRESOLVED, status,
                            reason=reason or "UNRESOLVED")

    if status == NOT_ESTABLISHED:
        return _disposition(UNRESOLVED, status,
                            reason=reason or "NOT_ESTABLISHED")

    if status == CONFLICTED:
        return _disposition(
            UNRESOLVED, status, blocked=True,
            reason=reason or conflict_id or "CONFLICTED_REQUIRES_RESOLUTION")

    if status == ENGINEERING_APPROVAL_REQUIRED:
        return _disposition(
            UNRESOLVED, status, requires_approval=True,
            reason=reason or "ENGINEERING_APPROVAL_REQUIRED")

    return _disposition(
        UNRESOLVED, status or None, blocked=True,
        reason=reason or "UNRECOGNISED_LEGACY_STATUS")


def promotion_to_user_facing(
    decision: Any, *, assumption: Assumption | None = None,
    project_id: str | None = None,
) -> EvidenceDisposition:
    """Map an ``evidence_promotion.PromotionDecision`` without over-promoting.

    A promoted source-supported fact is OBSERVED, never CONFIRMED, unless the
    claim carries a valid confirmation record.  A promotion CANDIDATE is mapped
    from its source status and promotion reasons, not flattened wholesale:
    genuine source/AI candidates may be OBSERVED; unresolved/not-established
    information is UNRESOLVED/blocked; an assumption is ASSUMED only with a valid
    :class:`Assumption`; approval-required information keeps
    ``requires_approval=True``; a bare CONFIRMED source status is never promoted
    to CONFIRMED; an unknown status is UNRESOLVED/blocked.

    A confirmation is bound to the claim's project and entity.  ``project_id``
    supplies the project identity because the current ``EvidenceClaim`` has no
    project field; a ``project_id`` on the decision or claim is also honoured as
    a fallback.  Omitted/empty project or entity fails closed to ``UNRESOLVED``;
    it never acts as a wildcard.  ``PromotionDecision``'s convenience property
    calls this without a project, so a confirmed claim reached through that
    property is deliberately ``UNRESOLVED``.
    """
    status = str(getattr(decision, "status", "") or "").upper()
    claim = getattr(decision, "claim", None)
    source_present = bool(getattr(claim, "source", None)) if claim is not None else False
    confirmation = getattr(claim, "confirmation", None) if claim is not None else None
    calculation = getattr(claim, "calculation", None) if claim is not None else None
    source_status = (
        str(getattr(claim, "source_status", "") or "").upper()
        if claim is not None else "")
    reasons = tuple(
        str(item) for item in (getattr(decision, "reasons", ()) or ()))

    if status == PROMOTION_PROMOTED_FACT:
        claim_value = getattr(claim, "value", None) if claim is not None else None
        if is_valid_confirmation(confirmation):
            if claim is None:
                return _disposition(
                    UNRESOLVED, status, blocked=True,
                    reason="CONFIRMATION_CLAIM_REQUIRED")
            claim_entity = _text(getattr(claim, "entity_id", None))
            if not claim_entity:
                return _disposition(
                    UNRESOLVED, status, blocked=True,
                    reason="CONFIRMATION_ENTITY_REQUIRED")
            if claim_entity != confirmation.entity_id:
                return _disposition(
                    UNRESOLVED, status, blocked=True,
                    reason="CONFIRMATION_ENTITY_MISMATCH")
            claim_project = (
                _text(project_id) if project_id is not None
                else _text(getattr(decision, "project_id", None)))
            if not claim_project:
                claim_project = _text(getattr(claim, "project_id", None))
            if not claim_project:
                return _disposition(
                    UNRESOLVED, status, blocked=True,
                    reason="CONFIRMATION_PROJECT_REQUIRED")
            if claim_project != confirmation.project_id:
                return _disposition(
                    UNRESOLVED, status, blocked=True,
                    reason="CONFIRMATION_PROJECT_MISMATCH")
            claim_field = str(getattr(claim, "canonical_field", "") or "")
            if confirmation.field not in (
                    claim_field, str(getattr(claim, "field", "") or "")):
                return _disposition(
                    UNRESOLVED, status, blocked=True,
                    reason="CONFIRMATION_FIELD_MISMATCH")
            if not confirmation_values_match(confirmation.value, claim_value):
                return _disposition(
                    UNRESOLVED, status, blocked=True,
                    reason="CONFIRMATION_VALUE_MISMATCH")
        return legacy_to_user_facing(
            FACT, source_present=source_present,
            value_present=(claim_value is not None),
            confirmation=confirmation,
            reason="PROMOTED_SOURCE_SUPPORTED")
    if status == PROMOTION_PROMOTED_DERIVED:
        return legacy_to_user_facing(
            DERIVED, source_present=source_present,
            calculation_present=bool(calculation),
            reason="PROMOTED_DERIVED")
    if status == PROMOTION_CANDIDATE:
        if not source_present:
            return _disposition(
                UNRESOLVED, status,
                reason="CANDIDATE_WITHOUT_SOURCE")
        # Approval-required sources keep their approval requirement.
        if source_status in _CANDIDATE_APPROVAL_STATUSES:
            if is_valid_assumption(assumption):
                return _disposition(
                    ASSUMED, status, assumption=assumption,
                    requires_approval=True,
                    reason="REQUIRES_APPROVAL_WITH_RULE")
            return _disposition(
                UNRESOLVED, status, requires_approval=True,
                reason="REQUIRES_APPROVAL_WITHOUT_RULE")
        # An assumption is ASSUMED only with a valid rule/citation/flag record.
        if source_status in _CANDIDATE_ASSUMPTION_STATUSES:
            if is_valid_assumption(assumption):
                return _disposition(
                    ASSUMED, status, assumption=assumption,
                    requires_approval=True,
                    reason="ASSUMPTION_RULE_BACKED")
            return _disposition(
                UNRESOLVED, status, blocked=True,
                requires_approval=True,
                reason="ASSUMPTION_WITHOUT_RULE")
        # A source status of CONFIRMED is not a valid M2 confirmation and this
        # decision was not promoted; never carry the string through.
        if source_status in _CANDIDATE_CONFIRMED_STATUSES:
            return _disposition(
                UNRESOLVED, status, blocked=True,
                reason="CONFIRMED_SOURCE_NOT_PROMOTED")
        if source_status in _CANDIDATE_UNRESOLVED_STATUSES:
            return _disposition(
                UNRESOLVED, status, blocked=True,
                reason=f"PROMOTION_{source_status}")
        if any(reason in _CANDIDATE_UNRESOLVED_REASONS for reason in reasons):
            return _disposition(
                UNRESOLVED, status, blocked=True,
                reason="PROMOTION_CANDIDATE_UNRESOLVED")
        # Genuine source/AI observations may be shown as OBSERVED, not confirmed.
        # This check is deliberately after the fail-closed status/reason checks:
        # an unresolved or approval-required source cannot be rescued by an
        # observation reason.
        if any(reason in _CANDIDATE_OBSERVATION_REASONS for reason in reasons):
            return _disposition(
                OBSERVED, status,
                reason="CANDIDATE_AWAITING_REVIEW_NOT_CONFIRMED")
        if source_status in _CANDIDATE_OBSERVATION_STATUSES:
            return _disposition(
                OBSERVED, status,
                reason="CANDIDATE_AWAITING_REVIEW_NOT_CONFIRMED")
        # Unknown/unsupported source status: fail closed, never OBSERVED.
        return _disposition(
            UNRESOLVED, status, blocked=True,
            reason="PROMOTION_CANDIDATE_STATUS_UNRECOGNISED")
    if status == PROMOTION_REQUIRES_APPROVAL:
        if is_valid_assumption(assumption):
            return _disposition(
                ASSUMED, status, assumption=assumption, requires_approval=True,
                reason="REQUIRES_APPROVAL_WITH_RULE")
        return _disposition(
            UNRESOLVED, status, requires_approval=True,
            reason="REQUIRES_APPROVAL_WITHOUT_RULE")
    if status == PROMOTION_FABRICATOR_DECISION:
        return _disposition(
            OBSERVED, status,
            reason="FABRICATOR_DECISION_RECORDED_NOT_DESIGN_FACT")
    if status == PROMOTION_BLOCKED_CONFLICT or status.startswith(
            PROMOTION_BLOCKED_PREFIX):
        return _disposition(
            UNRESOLVED, status, blocked=True,
            reason=f"PROMOTION_{status}")
    return _disposition(
        UNRESOLVED, status or None, blocked=True,
        reason="UNRECOGNISED_PROMOTION_STATUS")
