"""G1.6.4 Slice 2 — typed human decisions and fabricator-first workflow.

This module is purely additive.  It records **what a person said** and keeps a
separate statement of whether that response has authority.  It never changes a
``Finding``, a ``ProjectField``, evidence promotion, merge or supersession
semantics, and it never grants an approval or fabrication permission.

The authority rules are deliberately narrow:

* Only a fabricator-owned manufacturing preference (``fabrication_mark``,
  ``orientation``, ``slot_cutout``) can be ``AUTHORITATIVE``.
* A fabricator decision is authoritative only when the respondent's identity is
  an authenticated workspace member **and** a trusted server-side project-role
  result confirms the ``FABRICATOR`` role for this project.  A caller-supplied
  role string is never proof.
* Engineering confirmation and formal engineering approval are always
  ``RECORDED_NOT_AUTHORITATIVE`` or ``REFERRED``.  No qualified-engineer
  credential or authority registry exists, so a supplied role, signature or
  document flag is not authenticated professional authority.
* Every record carries ``approval_status=NOT_AN_APPROVAL`` and
  ``fabrication_permission_granted=False``.  G1.4 remains the only
  fabrication-permission path.
* A non-authoritative response is retained as context/referral.  It cannot
  resolve a design fact, quantity, identity, engineering-approval requirement or
  design contradiction.

The existing system can authenticate workspace membership
(``production_review.identity``/``authorization``) but it does **not** establish
a project-specific fabricator role.  ``UnavailableProjectRoleVerifier`` is the
only production verifier and fails closed; therefore no production fabricator
decision becomes authoritative in Slice 2.  A trusted verifier may be supplied
by an external boundary; ``PROJECT_ROLE_AUTHORITY_ESTABLISHED`` records the
current governance limitation.

No I/O, database, network, CAD, fabrication or approval path exists here.
"""
from __future__ import annotations

import dataclasses
import re
from collections.abc import Mapping, Sequence
from typing import Any, Protocol, runtime_checkable

from app.cad_engine.a006_source_registry import (
    DEFAULT_SOURCE_REGISTRY,
    SourceRegistry,
)
from app.cad_engine.evidence_promotion import (
    APPROVAL as FIELD_CLASS_APPROVAL,
    APPROVAL_FIELDS,
    ASSEMBLY_FIELDS,
    AUTHORITY_ENGINEER_APPROVAL,
    AUTHORITY_ENGINEER_CONFIRMATION,
    AUTHORITY_FABRICATOR_INTERPRETATION,
    AUTHORITY_FABRICATOR_PREFERENCE,
    CALLOUT_FIELDS,
    CONNECTION_FIELDS,
    DESIGN_FACT as FIELD_CLASS_DESIGN_FACT,
    IDENTITY as FIELD_CLASS_IDENTITY,
    IDENTITY_FIELDS,
    MANUFACTURING_FIELDS,
    MANUFACTURING_PREFERENCE as FIELD_CLASS_MANUFACTURING_PREFERENCE,
    MEMBER_FIELDS,
    PART_FIELDS,
    QUANTITY as FIELD_CLASS_QUANTITY,
    QUANTITY_FIELDS,
    field_class,
)
from app.cad_engine.investigation_contracts import (
    AUTHORITY_CLASSES,
    ESCALATION_FABRICATOR_DECISION,
    EvidenceAddress,
    InvestigationRefused,
    canonical_json,
    identity,
)
from app.cad_engine.investigation_decision_state import (
    InvestigationDecisionState,
)
from app.cad_engine.project_structural_model import ProjectModel
from app.cad_engine.evidence_vocabulary import (
    ConfirmationRecord,
    ConfirmationRefused,
    confirmation_values_match,
    _issue_seal,
    _seal_confirmation,
    _seal_is_valid,
    _value_part,
)

__all__ = [
    "DESIGN_FACT",
    "FABRICATOR_DECISION",
    "ENGINEERING_CONFIRMATION",
    "FORMAL_ENGINEERING_APPROVAL",
    "DECISION_CATEGORIES",
    "OWNER_FABRICATOR",
    "OWNER_ENGINEER",
    "OWNER_DESIGNER",
    "OWNER_PROJECT_OWNER",
    "OWNER_UNRESOLVED",
    "DECISION_OWNERS",
    "IDENTITY_AUTHENTICATED_WORKSPACE_MEMBER",
    "IDENTITY_UNVERIFIED_EXTERNAL_RESPONDENT",
    "IDENTITY_LOCAL_OWNER",
    "IDENTITY_NOT_RECORDED",
    "DECISION_IDENTITY_STATUSES",
    "AUTHENTICATION_AUTHENTICATED",
    "AUTHENTICATION_UNVERIFIED",
    "AUTHENTICATION_LOCAL",
    "AUTHENTICATION_NOT_RECORDED",
    "DECISION_AUTHENTICATION_STATUSES",
    "AUTHORITY_AUTHORITATIVE",
    "AUTHORITY_RECORDED_NOT_AUTHORITATIVE",
    "AUTHORITY_REFERRED",
    "AUTHORITY_REJECTED",
    "DECISION_AUTHORITY_STATUSES",
    "LIFECYCLE_OPEN",
    "LIFECYCLE_RECORDED",
    "LIFECYCLE_REFERRED",
    "LIFECYCLE_REJECTED",
    "LIFECYCLE_SUPERSEDED",
    "LIFECYCLE_WITHDRAWN",
    "DECISION_LIFECYCLE_STATUSES",
    "RESPONSE_CONFIRM",
    "RESPONSE_SELECT_ALTERNATIVE",
    "RESPONSE_PROVIDE_VALUE",
    "RESPONSE_PROVIDE_DIMENSION",
    "RESPONSE_ADD_COMMENT",
    "RESPONSE_REFER_TO_ENGINEER",
    "RESPONSE_NOT_SURE",
    "RESPONSE_APPROVE_REFERENCE",
    "DECISION_RESPONSE_KINDS",
    "REFERRAL_RESPONSE_KINDS",
    "APPROVAL_NOT_AN_APPROVAL",
    "FABRICATOR_BASES",
    "CONFLICT_REQUIRES_RECONCILIATION",
    "PROJECT_ROLE_AUTHORITY_ESTABLISHED",
    "ProjectRoleVerification",
    "ProjectRoleVerificationPort",
    "UnavailableProjectRoleVerifier",
    "DecisionActor",
    "SourceProvenance",
    "DecisionRequest",
    "DecisionRequestTransition",
    "DecisionRequestRecord",
    "DecisionEvaluation",
    "HumanDecision",
    "DecisionPolicy",
    "DecisionReinvestigationPlan",
    "determine_request_terms",
    "request_decision",
    "build_decision_request_record",
    "record_decision",
    "refer_decision",
    "evaluate_decision",
    "validate_decision_request_references",
    "plan_reinvestigation",
    "confirmation_from_decision",
]

# ---------------------------------------------------------------------------
# Categories, owners, identity, authority and lifecycle
# ---------------------------------------------------------------------------
DESIGN_FACT = "DESIGN_FACT"
FABRICATOR_DECISION = "FABRICATOR_DECISION"
ENGINEERING_CONFIRMATION = "ENGINEERING_CONFIRMATION"
FORMAL_ENGINEERING_APPROVAL = "FORMAL_ENGINEERING_APPROVAL"
DECISION_CATEGORIES = (
    DESIGN_FACT,
    FABRICATOR_DECISION,
    ENGINEERING_CONFIRMATION,
    FORMAL_ENGINEERING_APPROVAL,
)

OWNER_FABRICATOR = "FABRICATOR"
OWNER_ENGINEER = "ENGINEER"
OWNER_DESIGNER = "DESIGNER"
OWNER_PROJECT_OWNER = "PROJECT_OWNER"
OWNER_UNRESOLVED = "UNRESOLVED"
DECISION_OWNERS = (
    OWNER_FABRICATOR,
    OWNER_ENGINEER,
    OWNER_DESIGNER,
    OWNER_PROJECT_OWNER,
    OWNER_UNRESOLVED,
)

IDENTITY_AUTHENTICATED_WORKSPACE_MEMBER = "AUTHENTICATED_WORKSPACE_MEMBER"
IDENTITY_UNVERIFIED_EXTERNAL_RESPONDENT = "UNVERIFIED_EXTERNAL_RESPONDENT"
IDENTITY_LOCAL_OWNER = "LOCAL_OWNER"
IDENTITY_NOT_RECORDED = "NOT_RECORDED"
DECISION_IDENTITY_STATUSES = (
    IDENTITY_AUTHENTICATED_WORKSPACE_MEMBER,
    IDENTITY_UNVERIFIED_EXTERNAL_RESPONDENT,
    IDENTITY_LOCAL_OWNER,
    IDENTITY_NOT_RECORDED,
)

AUTHENTICATION_AUTHENTICATED = "AUTHENTICATED"
AUTHENTICATION_UNVERIFIED = "UNVERIFIED"
AUTHENTICATION_LOCAL = "LOCAL"
AUTHENTICATION_NOT_RECORDED = "NOT_RECORDED"
DECISION_AUTHENTICATION_STATUSES = (
    AUTHENTICATION_AUTHENTICATED,
    AUTHENTICATION_UNVERIFIED,
    AUTHENTICATION_LOCAL,
    AUTHENTICATION_NOT_RECORDED,
)
_AUTHENTICATION_BY_IDENTITY = {
    IDENTITY_AUTHENTICATED_WORKSPACE_MEMBER: AUTHENTICATION_AUTHENTICATED,
    IDENTITY_UNVERIFIED_EXTERNAL_RESPONDENT: AUTHENTICATION_UNVERIFIED,
    IDENTITY_LOCAL_OWNER: AUTHENTICATION_LOCAL,
    IDENTITY_NOT_RECORDED: AUTHENTICATION_NOT_RECORDED,
}

AUTHORITY_AUTHORITATIVE = "AUTHORITATIVE"
AUTHORITY_RECORDED_NOT_AUTHORITATIVE = "RECORDED_NOT_AUTHORITATIVE"
AUTHORITY_REFERRED = "REFERRED"
AUTHORITY_REJECTED = "REJECTED"
DECISION_AUTHORITY_STATUSES = (
    AUTHORITY_AUTHORITATIVE,
    AUTHORITY_RECORDED_NOT_AUTHORITATIVE,
    AUTHORITY_REFERRED,
    AUTHORITY_REJECTED,
)

LIFECYCLE_OPEN = "OPEN"
LIFECYCLE_RECORDED = "RECORDED"
LIFECYCLE_REFERRED = "REFERRED"
LIFECYCLE_REJECTED = "REJECTED"
LIFECYCLE_SUPERSEDED = "SUPERSEDED"
LIFECYCLE_WITHDRAWN = "WITHDRAWN"
DECISION_LIFECYCLE_STATUSES = (
    LIFECYCLE_OPEN,
    LIFECYCLE_RECORDED,
    LIFECYCLE_REFERRED,
    LIFECYCLE_REJECTED,
    LIFECYCLE_SUPERSEDED,
    LIFECYCLE_WITHDRAWN,
)

RESPONSE_CONFIRM = "CONFIRM"
RESPONSE_SELECT_ALTERNATIVE = "SELECT_ALTERNATIVE"
RESPONSE_PROVIDE_VALUE = "PROVIDE_VALUE"
RESPONSE_PROVIDE_DIMENSION = "PROVIDE_DIMENSION"
RESPONSE_ADD_COMMENT = "ADD_COMMENT"
RESPONSE_REFER_TO_ENGINEER = "REFER_TO_ENGINEER"
RESPONSE_NOT_SURE = "NOT_SURE"
RESPONSE_APPROVE_REFERENCE = "APPROVE_REFERENCE"
DECISION_RESPONSE_KINDS = (
    RESPONSE_CONFIRM,
    RESPONSE_SELECT_ALTERNATIVE,
    RESPONSE_PROVIDE_VALUE,
    RESPONSE_PROVIDE_DIMENSION,
    RESPONSE_ADD_COMMENT,
    RESPONSE_REFER_TO_ENGINEER,
    RESPONSE_NOT_SURE,
    RESPONSE_APPROVE_REFERENCE,
)
REFERRAL_RESPONSE_KINDS = (RESPONSE_REFER_TO_ENGINEER, RESPONSE_NOT_SURE)

APPROVAL_NOT_AN_APPROVAL = "NOT_AN_APPROVAL"
CONFLICT_REQUIRES_RECONCILIATION = "CONFLICTED_REQUIRES_RECONCILIATION"

#: The only authority bases a fabricator manufacturing decision may carry.
FABRICATOR_BASES = frozenset({
    AUTHORITY_FABRICATOR_INTERPRETATION,
    AUTHORITY_FABRICATOR_PREFERENCE,
})

#: Governance limitation, stated once.  The existing trusted boundary proves
#: workspace membership, not a project-specific fabricator/engineering role.
PROJECT_ROLE_AUTHORITY_ESTABLISHED = False

_SHA256 = re.compile(r"^[0-9a-f]{64}$")

_DESIGN_FIELDS = frozenset().union(
    CONNECTION_FIELDS,
    PART_FIELDS,
    MEMBER_FIELDS,
    ASSEMBLY_FIELDS,
    CALLOUT_FIELDS,
)

_FABRICATOR_RESPONSE_KINDS = (
    RESPONSE_CONFIRM,
    RESPONSE_SELECT_ALTERNATIVE,
    RESPONSE_PROVIDE_VALUE,
    RESPONSE_ADD_COMMENT,
    RESPONSE_REFER_TO_ENGINEER,
    RESPONSE_NOT_SURE,
)
_ENGINEERING_RESPONSE_KINDS = (
    RESPONSE_CONFIRM,
    RESPONSE_SELECT_ALTERNATIVE,
    RESPONSE_PROVIDE_VALUE,
    RESPONSE_PROVIDE_DIMENSION,
    RESPONSE_ADD_COMMENT,
    RESPONSE_REFER_TO_ENGINEER,
    RESPONSE_NOT_SURE,
)
_APPROVAL_RESPONSE_KINDS = (
    RESPONSE_APPROVE_REFERENCE,
    RESPONSE_ADD_COMMENT,
    RESPONSE_REFER_TO_ENGINEER,
    RESPONSE_NOT_SURE,
)
_REFERRAL_RESPONSE_KINDS = (
    RESPONSE_ADD_COMMENT,
    RESPONSE_REFER_TO_ENGINEER,
    RESPONSE_NOT_SURE,
)


def _text(value: Any) -> str | None:
    return value if isinstance(value, str) and value.strip() else None


def _canonical_value(value: Any) -> Any:
    if isinstance(value, float):
        return round(value, 9)
    if isinstance(value, Mapping):
        return tuple(sorted(
            (str(key), _canonical_value(item)) for key, item in value.items()))
    if isinstance(value, (list, tuple)):
        return tuple(_canonical_value(item) for item in value)
    return value


def _values_differ(left: Any, right: Any) -> bool:
    if left is None or right is None:
        return False
    return _canonical_value(left) != _canonical_value(right)


# ---------------------------------------------------------------------------
# Ownership determination — reuse the existing field_class classifier
# ---------------------------------------------------------------------------
@dataclasses.dataclass(frozen=True)
class RequestTerms:
    category: str
    owner: str
    required_authority: str | None
    fabricator_first: bool
    referral_required: bool
    known_field: bool
    allowed_response_kinds: tuple[str, ...]


def determine_request_terms(field: str) -> RequestTerms:
    """Determine category/owner from the existing field classifier.

    Only ``MANUFACTURING_FIELDS`` are fabricator-owned.  Quantity, identity and
    approval are never fabricator-owned.  An unknown field is referred rather
    than defaulted to a fabricator decision.
    """
    if not _text(field):
        raise InvestigationRefused(
            "DECISION_FIELD_MISSING", "field is required.")
    classification = field_class(field)
    if classification == FIELD_CLASS_MANUFACTURING_PREFERENCE:
        return RequestTerms(
            category=FABRICATOR_DECISION,
            owner=OWNER_FABRICATOR,
            required_authority=AUTHORITY_FABRICATOR_PREFERENCE,
            fabricator_first=True,
            referral_required=False,
            known_field=True,
            allowed_response_kinds=_FABRICATOR_RESPONSE_KINDS)
    if classification == FIELD_CLASS_QUANTITY:
        return RequestTerms(
            category=DESIGN_FACT,
            owner=OWNER_UNRESOLVED,
            required_authority=None,
            fabricator_first=False,
            referral_required=True,
            known_field=True,
            allowed_response_kinds=_REFERRAL_RESPONSE_KINDS)
    if classification == FIELD_CLASS_APPROVAL:
        return RequestTerms(
            category=FORMAL_ENGINEERING_APPROVAL,
            owner=OWNER_ENGINEER,
            required_authority=AUTHORITY_ENGINEER_APPROVAL,
            fabricator_first=False,
            referral_required=False,
            known_field=True,
            allowed_response_kinds=_APPROVAL_RESPONSE_KINDS)
    if classification == FIELD_CLASS_IDENTITY:
        return RequestTerms(
            category=DESIGN_FACT,
            owner=OWNER_UNRESOLVED,
            required_authority=None,
            fabricator_first=False,
            referral_required=True,
            known_field=True,
            allowed_response_kinds=_REFERRAL_RESPONSE_KINDS)
    if field in _DESIGN_FIELDS:
        return RequestTerms(
            category=DESIGN_FACT,
            owner=OWNER_ENGINEER,
            required_authority=AUTHORITY_ENGINEER_CONFIRMATION,
            fabricator_first=False,
            referral_required=False,
            known_field=True,
            allowed_response_kinds=_ENGINEERING_RESPONSE_KINDS)
    return RequestTerms(
        category=DESIGN_FACT,
        owner=OWNER_UNRESOLVED,
        required_authority=None,
        fabricator_first=False,
        referral_required=True,
        known_field=False,
        allowed_response_kinds=_REFERRAL_RESPONSE_KINDS)


def terms_compatible(
    field: str,
    category: str,
    owner: str,
    required_authority: str | None,
) -> bool:
    """Whether a category/owner/authority triple is allowed for a field.

    The existing field classifier remains the authority.  A design field may
    carry a ``DESIGN_FACT`` or ``ENGINEERING_CONFIRMATION`` request; approval
    fields may carry a ``FORMAL_ENGINEERING_APPROVAL`` request; only
    ``MANUFACTURING_FIELDS`` may carry a ``FABRICATOR_DECISION`` request.
    """
    classification = field_class(field)
    if classification == FIELD_CLASS_MANUFACTURING_PREFERENCE:
        return (
            category == FABRICATOR_DECISION
            and owner == OWNER_FABRICATOR
            and required_authority in FABRICATOR_BASES)
    if classification == FIELD_CLASS_APPROVAL:
        return (
            category == FORMAL_ENGINEERING_APPROVAL
            and owner == OWNER_ENGINEER
            and required_authority == AUTHORITY_ENGINEER_APPROVAL)
    if classification in (FIELD_CLASS_QUANTITY, FIELD_CLASS_IDENTITY):
        return (
            category in (DESIGN_FACT, ENGINEERING_CONFIRMATION)
            and owner in (OWNER_UNRESOLVED, OWNER_ENGINEER)
            and required_authority in (
                None, AUTHORITY_ENGINEER_CONFIRMATION))
    if field in _DESIGN_FIELDS:
        return (
            category in (DESIGN_FACT, ENGINEERING_CONFIRMATION)
            and owner in (OWNER_ENGINEER, OWNER_UNRESOLVED)
            and required_authority in (
                None, AUTHORITY_ENGINEER_CONFIRMATION))
    return (
        category in (DESIGN_FACT, ENGINEERING_CONFIRMATION)
        and owner in (OWNER_UNRESOLVED, OWNER_ENGINEER)
        and required_authority in (
            None, AUTHORITY_ENGINEER_CONFIRMATION))


def terms_for_category(
    field: str, category: str | None = None,
) -> RequestTerms:
    """Return request terms for an explicit category, or the default terms."""
    base = determine_request_terms(field)
    if category is None or category == base.category:
        return base
    if category == ENGINEERING_CONFIRMATION and (
            base.category == DESIGN_FACT):
        return RequestTerms(
            category=ENGINEERING_CONFIRMATION,
            owner=OWNER_ENGINEER,
            required_authority=AUTHORITY_ENGINEER_CONFIRMATION,
            fabricator_first=False,
            referral_required=base.referral_required,
            known_field=base.known_field,
            allowed_response_kinds=_ENGINEERING_RESPONSE_KINDS)
    raise InvestigationRefused(
        "DECISION_CATEGORY_NOT_COMPATIBLE",
        f"category {category!r} is not compatible with field {field!r}.")


# ---------------------------------------------------------------------------
# Trusted project-role verification boundary
# ---------------------------------------------------------------------------
_VERIFICATION_SEAL_KIND = "project-role-verification"


@dataclasses.dataclass(frozen=True)
class ProjectRoleVerification:
    """The result of a trusted server-side project-role query.

    It proves only what the verifier was configured to prove.  The production
    verifier never verifies because no project-role authority registry exists.
    ``verified=True`` is only a *claim* unless the opaque in-process authority
    token is attached.  The token is minted by the trusted verifier path (or the
    explicitly synthetic test helper under ``tests/``); a hand-built
    ``ProjectRoleVerification(verified=True)`` is untrusted and cannot support a
    valid confirmation.
    """

    verified: bool
    project_id: str | None = None
    user_id: str | None = None
    role: str | None = None
    authority_reference: str | None = None
    verification_basis: str = "NONE"
    blocking_reasons: tuple[str, ...] = ()
    #: Opaque in-process proof of authority.  Never serialised as a credential.
    authority_token: object | None = dataclasses.field(
        default=None, repr=False, compare=False)

    def __post_init__(self) -> None:
        object.__setattr__(self, "blocking_reasons", tuple(self.blocking_reasons))
        if not isinstance(self.verified, bool):
            raise InvestigationRefused(
                "PROJECT_ROLE_VERIFICATION_INVALID",
                "verified must be a bool.")
        if self.verified:
            for name in ("project_id", "user_id", "role",
                         "authority_reference"):
                if not _text(getattr(self, name)):
                    raise InvestigationRefused(
                        "PROJECT_ROLE_VERIFICATION_INCOMPLETE",
                        f"{name} is required when verified.")
            if self.role not in DECISION_OWNERS:
                raise InvestigationRefused(
                    "PROJECT_ROLE_VERIFICATION_INVALID",
                    f"unknown verified role {self.role!r}.")
        for value in self.blocking_reasons:
            if not _text(value):
                raise InvestigationRefused(
                    "PROJECT_ROLE_VERIFICATION_INVALID",
                    "blocking reasons must be non-empty strings.")

    def _content_parts(self) -> tuple[Any, ...]:
        return (
            self.verified, self.project_id, self.user_id, self.role,
            self.authority_reference, self.verification_basis,
            tuple(self.blocking_reasons))

    @property
    def authority_trusted(self) -> bool:
        """True only when a seal issued for exactly this content is attached."""
        return _seal_is_valid(
            self.authority_token, _VERIFICATION_SEAL_KIND,
            self._content_parts())

    def as_mapping(self) -> dict[str, Any]:
        return {
            "verified": self.verified,
            "project_id": self.project_id,
            "user_id": self.user_id,
            "role": self.role,
            "authority_reference": self.authority_reference,
            "verification_basis": self.verification_basis,
            "blocking_reasons": list(self.blocking_reasons),
            "authority_trusted": self.authority_trusted,
        }


def _seal_verification(
        verification: ProjectRoleVerification) -> ProjectRoleVerification:
    """Return ``verification`` sealed for its exact content (trusted path only)."""
    return dataclasses.replace(
        verification,
        authority_token=_issue_seal(
            _VERIFICATION_SEAL_KIND, verification._content_parts()))


@runtime_checkable
class ProjectRoleVerificationPort(Protocol):
    """The only path that may establish a project-role authority result."""

    def verify_project_role(
        self,
        *,
        project_id: str,
        user_id: str,
        claimed_role: str,
        identity_status: str,
    ) -> ProjectRoleVerification:
        ...


class UnavailableProjectRoleVerifier:
    """The production verifier: no project-role authority exists, so it fails."""

    def verify_project_role(
        self,
        *,
        project_id: str,
        user_id: str,
        claimed_role: str,
        identity_status: str,
    ) -> ProjectRoleVerification:
        return ProjectRoleVerification(
            verified=False,
            project_id=project_id,
            user_id=user_id,
            role=claimed_role,
            authority_reference=None,
            verification_basis="NO_PRODUCTION_PROJECT_ROLE_AUTHORITY",
            blocking_reasons=("NO_PROJECT_ROLE_AUTHORITY_CONFIGURED",))


# ---------------------------------------------------------------------------
# Actor and provenance
# ---------------------------------------------------------------------------
@dataclasses.dataclass(frozen=True)
class DecisionActor:
    """Who responded, and the authority basis they assert.

    The asserted role/basis is recorded verbatim.  It is never proof on its own:
    authority requires a matching trusted ``ProjectRoleVerification``.
    """

    identity: str
    role: str
    identity_status: str
    authority_basis: str
    authentication_status: str = AUTHENTICATION_AUTHENTICATED
    authority_evidence_reference: str | None = None
    project_role_verification: ProjectRoleVerification | None = None

    def __post_init__(self) -> None:
        if not _text(self.identity):
            raise InvestigationRefused(
                "DECISION_ACTOR_IDENTITY_REQUIRED",
                "a decision actor needs an identity.")
        if self.role not in DECISION_OWNERS or self.role == OWNER_UNRESOLVED:
            raise InvestigationRefused(
                "DECISION_ACTOR_ROLE_INVALID",
                f"actor role must be one of "
                f"{[item for item in DECISION_OWNERS if item != OWNER_UNRESOLVED]}.")
        if self.identity_status not in DECISION_IDENTITY_STATUSES:
            raise InvestigationRefused(
                "DECISION_IDENTITY_STATUS_INVALID",
                f"identity_status must be one of "
                f"{list(DECISION_IDENTITY_STATUSES)}.")
        if self.authentication_status not in DECISION_AUTHENTICATION_STATUSES:
            raise InvestigationRefused(
                "DECISION_AUTHENTICATION_STATUS_INVALID",
                f"authentication_status must be one of "
                f"{list(DECISION_AUTHENTICATION_STATUSES)}.")
        expected = _AUTHENTICATION_BY_IDENTITY[self.identity_status]
        if self.authentication_status != expected:
            raise InvestigationRefused(
                "DECISION_AUTHENTICATION_MISMATCH",
                f"identity status {self.identity_status!r} requires "
                f"authentication status {expected!r}.")
        if self.authority_basis not in AUTHORITY_CLASSES:
            raise InvestigationRefused(
                "DECISION_AUTHORITY_BASIS_INVALID",
                f"unknown authority basis {self.authority_basis!r}.")
        if self.authority_evidence_reference is not None and not _text(
                self.authority_evidence_reference):
            raise InvestigationRefused(
                "DECISION_AUTHORITY_REFERENCE_INVALID",
                "authority_evidence_reference must be non-empty when supplied.")
        if self.project_role_verification is not None and not isinstance(
                self.project_role_verification, ProjectRoleVerification):
            raise InvestigationRefused(
                "DECISION_PROJECT_ROLE_VERIFICATION_INVALID",
                "project_role_verification must be a ProjectRoleVerification.")

    @property
    def fingerprint(self) -> str:
        return ":".join((
            self.identity,
            self.role,
            self.identity_status,
            self.authentication_status,
            self.authority_basis,
            self.authority_evidence_reference or "",
        ))

    def as_mapping(self) -> dict[str, Any]:
        return {
            "identity": self.identity,
            "role": self.role,
            "identity_status": self.identity_status,
            "authentication_status": self.authentication_status,
            "authority_basis": self.authority_basis,
            "authority_evidence_reference": self.authority_evidence_reference,
            "project_role_verification": (
                self.project_role_verification.as_mapping()
                if self.project_role_verification is not None else None),
            "fingerprint": self.fingerprint,
        }


@dataclasses.dataclass(frozen=True)
class SourceProvenance:
    """The respondent's supporting reference.  Not admitted design evidence."""

    document_reference: str | None = None
    revision: str | None = None
    sha256: str | None = None
    channel: str = "UNKNOWN"
    identity_reference: str | None = None
    note: str | None = None

    def __post_init__(self) -> None:
        for name in (
                "document_reference", "revision", "identity_reference", "note"):
            value = getattr(self, name)
            if value is not None and not _text(value):
                raise InvestigationRefused(
                    "DECISION_PROVENANCE_INVALID",
                    f"{name} must be non-empty when supplied.")
        if not _text(self.channel):
            raise InvestigationRefused(
                "DECISION_PROVENANCE_INVALID", "channel is required.")
        if self.sha256 is not None and not _SHA256.fullmatch(
                str(self.sha256).lower()):
            raise InvestigationRefused(
                "DECISION_PROVENANCE_SHA_INVALID",
                "sha256 must be a lowercase 64-character digest.")

    def as_mapping(self) -> dict[str, Any]:
        return {
            "document_reference": self.document_reference,
            "revision": self.revision,
            "sha256": self.sha256,
            "channel": self.channel,
            "identity_reference": self.identity_reference,
            "note": self.note,
        }


# ---------------------------------------------------------------------------
# Decision request
# ---------------------------------------------------------------------------
@dataclasses.dataclass(frozen=True)
class DecisionRequest:
    """One proposed decision question.  Not a decision and not a resolution."""

    project_id: str
    entity_id: str
    field: str
    category: str
    owner: str
    required_authority: str | None
    question: str
    project_revision: int
    title: str | None = None
    why_blocking: str | None = None
    evidence_refs: tuple[EvidenceAddress, ...] = ()
    originating_finding_ids: tuple[str, ...] = ()
    challenge_id: str | None = None
    contradiction_case_id: str | None = None
    escalation_id: str | None = None
    allowed_response_kinds: tuple[str, ...] = ()
    evidence_requirement: str | None = None
    fabricator_first: bool = False
    request_id: str = ""

    def __post_init__(self) -> None:
        for name in ("evidence_refs", "originating_finding_ids",
                     "allowed_response_kinds"):
            object.__setattr__(self, name, tuple(getattr(self, name)))
        for name in ("project_id", "entity_id", "field", "question"):
            if not _text(getattr(self, name)):
                raise InvestigationRefused(
                    "DECISION_REQUEST_INCOMPLETE", f"{name} is required.")
        if self.category not in DECISION_CATEGORIES:
            raise InvestigationRefused(
                "DECISION_CATEGORY_INVALID",
                f"unknown decision category {self.category!r}.")
        if self.owner not in DECISION_OWNERS:
            raise InvestigationRefused(
                "DECISION_OWNER_INVALID",
                f"unknown decision owner {self.owner!r}.")
        if self.required_authority is not None and (
                self.required_authority not in AUTHORITY_CLASSES):
            raise InvestigationRefused(
                "DECISION_AUTHORITY_INVALID",
                f"unknown required authority {self.required_authority!r}.")
        if not isinstance(self.project_revision, int) or isinstance(
                self.project_revision, bool) or self.project_revision < 0:
            raise InvestigationRefused(
                "DECISION_REVISION_INVALID",
                "project_revision must be a non-negative integer.")
        for name in ("title", "why_blocking", "challenge_id",
                     "contradiction_case_id", "escalation_id",
                     "evidence_requirement"):
            value = getattr(self, name)
            if value is not None and not _text(value):
                raise InvestigationRefused(
                    "DECISION_REQUEST_INCOMPLETE",
                    f"{name} must be non-empty when supplied.")
        if not isinstance(self.fabricator_first, bool):
            raise InvestigationRefused(
                "DECISION_REQUEST_INVALID",
                "fabricator_first must be a bool.")
        if any(not isinstance(item, EvidenceAddress)
               for item in self.evidence_refs):
            raise InvestigationRefused(
                "DECISION_EVIDENCE_INVALID",
                "every evidence ref must be an EvidenceAddress.")
        if not self.allowed_response_kinds:
            raise InvestigationRefused(
                "DECISION_RESPONSE_KINDS_REQUIRED",
                "allowed_response_kinds is required.")
        for kind in self.allowed_response_kinds:
            if kind not in DECISION_RESPONSE_KINDS:
                raise InvestigationRefused(
                    "DECISION_RESPONSE_KIND_INVALID",
                    f"unknown response kind {kind!r}.")
        if not terms_compatible(
                self.field, self.category, self.owner,
                self.required_authority):
            raise InvestigationRefused(
                "DECISION_REQUEST_TERMS_MISMATCH",
                "the request category/owner/required authority is not "
                "compatible with the existing field classifier.")
        if self.category == FABRICATOR_DECISION:
            if self.owner != OWNER_FABRICATOR:
                raise InvestigationRefused(
                    "DECISION_FABRICATOR_OWNERSHIP_INVALID",
                    "a fabricator decision must be owned by the fabricator.")
            if self.field not in MANUFACTURING_FIELDS:
                raise InvestigationRefused(
                    "DECISION_NOT_FABRICATOR_OWNED",
                    f"{self.field!r} is not a fabricator-owned "
                    "manufacturing field.")
        if not self.request_id:
            object.__setattr__(self, "request_id", identity(
                "DR",
                self.project_id,
                self.entity_id,
                self.field,
                self.category,
                self.owner,
                self.required_authority or "",
                self.question,
                self.title or "",
                self.why_blocking or "",
                tuple(item.address_id for item in self.evidence_refs),
                self.originating_finding_ids,
                self.challenge_id or "",
                self.contradiction_case_id or "",
                self.escalation_id or "",
                self.project_revision,
                self.allowed_response_kinds,
                self.evidence_requirement or "",
                self.fabricator_first,
            ))

    def as_mapping(self) -> dict[str, Any]:
        return {
            "request_id": self.request_id,
            "project_id": self.project_id,
            "entity_id": self.entity_id,
            "field": self.field,
            "category": self.category,
            "owner": self.owner,
            "required_authority": self.required_authority,
            "question": self.question,
            "title": self.title,
            "why_blocking": self.why_blocking,
            "project_revision": self.project_revision,
            "evidence_refs": [
                item.as_mapping() for item in self.evidence_refs],
            "originating_finding_ids": list(self.originating_finding_ids),
            "challenge_id": self.challenge_id,
            "contradiction_case_id": self.contradiction_case_id,
            "escalation_id": self.escalation_id,
            "allowed_response_kinds": list(self.allowed_response_kinds),
            "evidence_requirement": self.evidence_requirement,
            "fabricator_first": self.fabricator_first,
        }


# ---------------------------------------------------------------------------
# Request lifecycle
# ---------------------------------------------------------------------------
_REQUEST_TRANSITIONS: Mapping[str, frozenset[str]] = {
    LIFECYCLE_OPEN: frozenset({
        LIFECYCLE_RECORDED, LIFECYCLE_REFERRED, LIFECYCLE_REJECTED,
        LIFECYCLE_WITHDRAWN, LIFECYCLE_SUPERSEDED}),
    LIFECYCLE_REFERRED: frozenset({
        LIFECYCLE_OPEN, LIFECYCLE_RECORDED, LIFECYCLE_REJECTED,
        LIFECYCLE_WITHDRAWN, LIFECYCLE_SUPERSEDED}),
    LIFECYCLE_RECORDED: frozenset({
        LIFECYCLE_SUPERSEDED, LIFECYCLE_WITHDRAWN}),
    LIFECYCLE_REJECTED: frozenset({LIFECYCLE_SUPERSEDED}),
    LIFECYCLE_WITHDRAWN: frozenset({LIFECYCLE_SUPERSEDED}),
    LIFECYCLE_SUPERSEDED: frozenset(),
}


@dataclasses.dataclass(frozen=True)
class DecisionRequestTransition:
    """One immutable request-status transition."""

    request_id: str
    from_status: str
    to_status: str
    project_revision: int
    reason: str
    decision_id: str | None = None
    supersedes_request_id: str | None = None
    superseded_by_request_id: str | None = None

    def __post_init__(self) -> None:
        for name in ("request_id", "from_status", "to_status", "reason"):
            if not _text(getattr(self, name)):
                raise InvestigationRefused(
                    "DECISION_REQUEST_TRANSITION_INCOMPLETE",
                    f"{name} is required.")
        if self.from_status not in DECISION_LIFECYCLE_STATUSES \
                or self.to_status not in DECISION_LIFECYCLE_STATUSES:
            raise InvestigationRefused(
                "DECISION_REQUEST_TRANSITION_INVALID",
                "unknown request lifecycle status.")
        if self.to_status not in _REQUEST_TRANSITIONS.get(
                self.from_status, frozenset()):
            raise InvestigationRefused(
                "DECISION_REQUEST_TRANSITION_REFUSED",
                f"{self.from_status} -> {self.to_status} is not an allowed "
                "request transition.")
        if not isinstance(self.project_revision, int) or isinstance(
                self.project_revision, bool) or self.project_revision < 0:
            raise InvestigationRefused(
                "DECISION_REQUEST_TRANSITION_INVALID",
                "project_revision must be a non-negative integer.")
        for name in ("decision_id", "supersedes_request_id",
                     "superseded_by_request_id"):
            value = getattr(self, name)
            if value is not None and not _text(value):
                raise InvestigationRefused(
                    "DECISION_REQUEST_TRANSITION_INCOMPLETE",
                    f"{name} must be non-empty when supplied.")
        if self.to_status == LIFECYCLE_RECORDED and not _text(self.decision_id):
            raise InvestigationRefused(
                "DECISION_REQUEST_DECISION_REQUIRED",
                "a recorded request needs its decision id.")
        if self.to_status == LIFECYCLE_SUPERSEDED and not _text(
                self.superseded_by_request_id):
            raise InvestigationRefused(
                "DECISION_REQUEST_SUPERSESSION_REQUIRED",
                "a superseded request needs its superseding request id.")

    def as_mapping(self) -> dict[str, Any]:
        return {
            "request_id": self.request_id,
            "from_status": self.from_status,
            "to_status": self.to_status,
            "project_revision": self.project_revision,
            "reason": self.reason,
            "decision_id": self.decision_id,
            "supersedes_request_id": self.supersedes_request_id,
            "superseded_by_request_id": self.superseded_by_request_id,
        }


@dataclasses.dataclass(frozen=True)
class DecisionRequestRecord:
    """The immutable ledger record of one decision request."""

    request: DecisionRequest
    status: str
    history: tuple[DecisionRequestTransition, ...] = ()
    refusal_code: str | None = None
    refusal_statement: str | None = None
    decision_id: str | None = None
    supersedes_request_id: str | None = None
    superseded_by_request_id: str | None = None
    created_revision: int = 0
    updated_revision: int = 0

    def __post_init__(self) -> None:
        object.__setattr__(self, "history", tuple(self.history))
        if not isinstance(self.request, DecisionRequest):
            raise InvestigationRefused(
                "DECISION_REQUEST_INVALID",
                "request must be a DecisionRequest.")
        if self.status not in DECISION_LIFECYCLE_STATUSES:
            raise InvestigationRefused(
                "DECISION_REQUEST_INVALID",
                f"unknown request status {self.status!r}.")
        for name in ("created_revision", "updated_revision"):
            value = getattr(self, name)
            if not isinstance(value, int) or isinstance(value, bool) or value < 0:
                raise InvestigationRefused(
                    "DECISION_REQUEST_INVALID",
                    f"{name} must be a non-negative integer.")
        if self.updated_revision < self.created_revision:
            raise InvestigationRefused(
                "DECISION_REQUEST_INVALID",
                "updated_revision cannot be before created_revision.")
        for name in ("refusal_code", "refusal_statement", "decision_id",
                     "supersedes_request_id", "superseded_by_request_id"):
            value = getattr(self, name)
            if value is not None and not _text(value):
                raise InvestigationRefused(
                    "DECISION_REQUEST_INVALID",
                    f"{name} must be non-empty when supplied.")
        if self.supersedes_request_id == self.request.request_id:
            raise InvestigationRefused(
                "DECISION_REQUEST_INVALID", "a request cannot supersede itself.")
        if self.superseded_by_request_id == self.request.request_id:
            raise InvestigationRefused(
                "DECISION_REQUEST_INVALID",
                "a request cannot be superseded by itself.")
        if self.status == LIFECYCLE_SUPERSEDED and not _text(
                self.superseded_by_request_id):
            raise InvestigationRefused(
                "DECISION_REQUEST_INVALID",
                "a superseded request needs its superseding request id.")
        if self.superseded_by_request_id is not None and (
                self.status != LIFECYCLE_SUPERSEDED):
            raise InvestigationRefused(
                "DECISION_REQUEST_INVALID",
                "only a superseded request carries superseded_by_request_id.")
        if self.status == LIFECYCLE_REJECTED and (
                not _text(self.refusal_code)
                or not _text(self.refusal_statement)):
            raise InvestigationRefused(
                "DECISION_REQUEST_INVALID",
                "a rejected request needs its refusal code and statement.")
        self._validate_history()

    @property
    def request_id(self) -> str:
        return self.request.request_id

    def _validate_history(self) -> None:
        if not self.history:
            if self.status in (LIFECYCLE_OPEN, LIFECYCLE_REFERRED):
                return
            raise InvestigationRefused(
                "DECISION_REQUEST_HISTORY_INVALID",
                "a request without history must be OPEN or REFERRED.")
        previous = LIFECYCLE_OPEN
        for transition in self.history:
            if not isinstance(transition, DecisionRequestTransition):
                raise InvestigationRefused(
                    "DECISION_REQUEST_HISTORY_INVALID",
                    "every history item must be a DecisionRequestTransition.")
            if transition.request_id != self.request_id:
                raise InvestigationRefused(
                    "DECISION_REQUEST_HISTORY_INVALID",
                    "a history transition belongs to another request.")
            if transition.from_status != previous:
                raise InvestigationRefused(
                    "DECISION_REQUEST_HISTORY_INVALID",
                    "request history statuses are not contiguous.")
            previous = transition.to_status
        if previous != self.status:
            raise InvestigationRefused(
                "DECISION_REQUEST_HISTORY_INVALID",
                "the last request transition does not match the record status.")
        if self.history[-1].project_revision != self.updated_revision:
            raise InvestigationRefused(
                "DECISION_REQUEST_HISTORY_INVALID",
                "the last transition revision is not updated_revision.")

    def transition(
        self, transition: DecisionRequestTransition,
    ) -> "DecisionRequestRecord":
        if not isinstance(transition, DecisionRequestTransition):
            raise InvestigationRefused(
                "DECISION_REQUEST_TRANSITION_INVALID",
                "transition must be a DecisionRequestTransition.")
        if transition.request_id != self.request_id:
            raise InvestigationRefused(
                "DECISION_REQUEST_TRANSITION_INVALID",
                "the transition belongs to another request.")
        if transition.from_status != self.status:
            raise InvestigationRefused(
                "DECISION_REQUEST_TRANSITION_MISMATCH",
                f"request is {self.status}, not {transition.from_status}.")
        return dataclasses.replace(
            self,
            status=transition.to_status,
            history=self.history + (transition,),
            updated_revision=transition.project_revision,
            decision_id=(
                transition.decision_id
                if transition.to_status == LIFECYCLE_RECORDED
                else self.decision_id),
            superseded_by_request_id=(
                transition.superseded_by_request_id
                if transition.to_status == LIFECYCLE_SUPERSEDED
                else self.superseded_by_request_id),
            refusal_code=(
                "DECISION_REQUEST_REJECTED"
                if transition.to_status == LIFECYCLE_REJECTED
                else self.refusal_code),
            refusal_statement=(
                transition.reason
                if transition.to_status == LIFECYCLE_REJECTED
                else self.refusal_statement),
        )

    def as_mapping(self) -> dict[str, Any]:
        return {
            "request_id": self.request_id,
            "request": self.request.as_mapping(),
            "status": self.status,
            "history": [item.as_mapping() for item in self.history],
            "refusal_code": self.refusal_code,
            "refusal_statement": self.refusal_statement,
            "decision_id": self.decision_id,
            "supersedes_request_id": self.supersedes_request_id,
            "superseded_by_request_id": self.superseded_by_request_id,
            "created_revision": self.created_revision,
            "updated_revision": self.updated_revision,
        }


def build_decision_request_record(
    request: DecisionRequest,
) -> DecisionRequestRecord:
    """Build the initial immutable record for a request.

    A referral-required field starts ``REFERRED`` with an explicit
    ``OPEN -> REFERRED`` history entry; every other field starts ``OPEN``.
    """
    if not isinstance(request, DecisionRequest):
        raise InvestigationRefused(
            "DECISION_REQUEST_INVALID",
            "request must be a DecisionRequest.")
    terms = determine_request_terms(request.field)
    if terms.referral_required:
        transition = DecisionRequestTransition(
            request_id=request.request_id,
            from_status=LIFECYCLE_OPEN,
            to_status=LIFECYCLE_REFERRED,
            project_revision=request.project_revision,
            reason=(
                f"{request.field!r} is not fabricator-owned and no decision "
                "authority is established; the request is referred."),
        )
        return DecisionRequestRecord(
            request=request,
            status=LIFECYCLE_REFERRED,
            history=(transition,),
            created_revision=request.project_revision,
            updated_revision=request.project_revision)
    return DecisionRequestRecord(
        request=request,
        status=LIFECYCLE_OPEN,
        created_revision=request.project_revision,
        updated_revision=request.project_revision)


# ---------------------------------------------------------------------------
# Policy evaluation
# ---------------------------------------------------------------------------
@dataclasses.dataclass(frozen=True)
class DecisionEvaluation:
    """The policy's deterministic verdict on one proposed response."""

    accepted: bool
    category: str
    owner: str
    required_authority: str | None
    authority_status: str
    lifecycle_status: str
    code: str
    statement: str
    refusal_code: str | None = None
    refusal_statement: str | None = None
    further_confirmation_required: bool = False
    formal_approval_required: bool = False
    formal_approval_reference: str | None = None
    conflict_status: str | None = None
    conflicting_finding_ids: tuple[str, ...] = ()
    conflicting_decision_ids: tuple[str, ...] = ()
    reconciliation_required: bool = False
    fabricator_authority_verified: bool = False
    project_role_verification: ProjectRoleVerification | None = None

    def __post_init__(self) -> None:
        for name in ("conflicting_finding_ids", "conflicting_decision_ids"):
            object.__setattr__(self, name, tuple(getattr(self, name)))
        if self.lifecycle_status not in DECISION_LIFECYCLE_STATUSES:
            raise InvestigationRefused(
                "DECISION_EVALUATION_INVALID",
                f"unknown lifecycle status {self.lifecycle_status!r}.")
        if self.authority_status not in DECISION_AUTHORITY_STATUSES:
            raise InvestigationRefused(
                "DECISION_EVALUATION_INVALID",
                f"unknown authority status {self.authority_status!r}.")
        if not isinstance(self.accepted, bool):
            raise InvestigationRefused(
                "DECISION_EVALUATION_INVALID", "accepted must be a bool.")
        if self.lifecycle_status == LIFECYCLE_REJECTED and (
                not _text(self.refusal_code)
                or not _text(self.refusal_statement)):
            raise InvestigationRefused(
                "DECISION_EVALUATION_INVALID",
                "a rejected evaluation needs its refusal code and statement.")
        if self.authority_status == AUTHORITY_AUTHORITATIVE and (
                self.lifecycle_status != LIFECYCLE_RECORDED):
            raise InvestigationRefused(
                "DECISION_EVALUATION_INVALID",
                "only a recorded decision can be authoritative.")

    def as_mapping(self) -> dict[str, Any]:
        return {
            "accepted": self.accepted,
            "category": self.category,
            "owner": self.owner,
            "required_authority": self.required_authority,
            "authority_status": self.authority_status,
            "lifecycle_status": self.lifecycle_status,
            "code": self.code,
            "statement": self.statement,
            "refusal_code": self.refusal_code,
            "refusal_statement": self.refusal_statement,
            "further_confirmation_required": (
                self.further_confirmation_required),
            "formal_approval_required": self.formal_approval_required,
            "formal_approval_reference": self.formal_approval_reference,
            "conflict_status": self.conflict_status,
            "conflicting_finding_ids": list(self.conflicting_finding_ids),
            "conflicting_decision_ids": list(self.conflicting_decision_ids),
            "reconciliation_required": self.reconciliation_required,
            "fabricator_authority_verified": (
                self.fabricator_authority_verified),
            "project_role_verification": (
                self.project_role_verification.as_mapping()
                if self.project_role_verification is not None else None),
        }


def _reject(
    *, request: DecisionRequest, code: str, statement: str,
) -> DecisionEvaluation:
    return DecisionEvaluation(
        accepted=False,
        category=request.category,
        owner=request.owner,
        required_authority=request.required_authority,
        authority_status=AUTHORITY_REJECTED,
        lifecycle_status=LIFECYCLE_REJECTED,
        code=code,
        statement=statement,
        refusal_code=code,
        refusal_statement=statement)


def _reference_error(
    request: DecisionRequest,
    model: ProjectModel,
    ledger: InvestigationDecisionState,
) -> tuple[str, str] | None:
    findings = {item.finding_id: item for item in model.findings}
    for finding_id in request.originating_finding_ids:
        finding = findings.get(finding_id)
        if finding is None:
            return (
                "DECISION_REFERENCE_UNKNOWN_FINDING",
                f"originating finding {finding_id!r} is not in the model.")
        if finding.entity_id != request.entity_id \
                or finding.field != request.field:
            return (
                "DECISION_REFERENCE_SCOPE_MISMATCH",
                "an originating finding does not match the request entity/field.")
    if request.challenge_id is not None:
        challenge = ledger.challenge_by_id(request.challenge_id)
        if challenge is None:
            return (
                "DECISION_REFERENCE_UNKNOWN_CHALLENGE",
                f"challenge {request.challenge_id!r} is not in the ledger.")
        if challenge.target_entity_id != request.entity_id \
                or challenge.target_field != request.field:
            return (
                "DECISION_REFERENCE_SCOPE_MISMATCH",
                "the challenge target does not match the request entity/field.")
        if request.category == FABRICATOR_DECISION and (
                challenge.target_field not in MANUFACTURING_FIELDS):
            return (
                "DECISION_SCOPE_MISMATCH",
                "a fabricator decision cannot resolve a challenge on a "
                "non-manufacturing field.")
    if request.contradiction_case_id is not None:
        case = ledger.case_by_id(request.contradiction_case_id)
        if case is None:
            return (
                "DECISION_REFERENCE_UNKNOWN_CASE",
                f"contradiction case {request.contradiction_case_id!r} is not "
                "in the ledger.")
        if case.entity_id != request.entity_id \
                or case.field != request.field:
            return (
                "DECISION_REFERENCE_SCOPE_MISMATCH",
                "the contradiction case does not match the request "
                "entity/field.")
        if request.category == FABRICATOR_DECISION:
            return (
                "DECISION_AUTHORITY_MISMATCH",
                "a fabricator decision cannot resolve a design contradiction.")
    if request.escalation_id is not None:
        escalation = next(
            (item for item in model.escalations
             if item.escalation_id == request.escalation_id), None)
        if escalation is None:
            return (
                "DECISION_REFERENCE_UNKNOWN_ESCALATION",
                f"escalation {request.escalation_id!r} is not in the model.")
        if request.entity_id not in escalation.affected_entities or (
                request.field not in escalation.affected_fields):
            return (
                "DECISION_REFERENCE_SCOPE_MISMATCH",
                "the escalation does not name the request entity/field.")
        if request.category == FABRICATOR_DECISION:
            if escalation.kind != ESCALATION_FABRICATOR_DECISION or (
                    escalation.required_authority not in FABRICATOR_BASES):
                return (
                    "DECISION_AUTHORITY_MISMATCH",
                    "a fabricator decision may resolve only a "
                    "fabricator-decision escalation on the same matter.")
    return None


def validate_decision_request_references(
    request: DecisionRequest,
    *,
    model: ProjectModel,
    ledger: InvestigationDecisionState,
) -> None:
    """Raise when a request's finding/challenge/case/escalation refs are bad."""
    if not isinstance(request, DecisionRequest):
        raise InvestigationRefused(
            "DECISION_REQUEST_INVALID",
            "request must be a DecisionRequest.")
    if not isinstance(model, ProjectModel):
        raise InvestigationRefused(
            "MODEL_INVALID", "model must be a ProjectModel.")
    if not isinstance(ledger, InvestigationDecisionState):
        raise InvestigationRefused(
            "DECISION_LEDGER_INVALID",
            "ledger must be an InvestigationDecisionState.")
    error = _reference_error(request, model, ledger)
    if error is not None:
        raise InvestigationRefused(error[0], error[1])


def _conflict(
    request: DecisionRequest,
    model: ProjectModel,
    existing_decisions: Sequence["HumanDecision"],
    *,
    response_value: Any,
    category: str,
) -> tuple[str | None, tuple[str, ...], tuple[str, ...]]:
    finding_ids = tuple(sorted(
        item.finding_id for item in model.findings
        if item.entity_id == request.entity_id
        and item.field == request.field
        and item.superseded_by is None
        and _values_differ(item.value, response_value)))
    decision_ids = tuple(sorted(
        item.decision_id for item in existing_decisions
        if item.project_id == request.project_id
        and item.entity_id == request.entity_id
        and item.field == request.field
        and item.category == category
        and item.lifecycle_status == LIFECYCLE_RECORDED
        and _values_differ(item.response_value, response_value)))
    if finding_ids or decision_ids:
        return (
            CONFLICT_REQUIRES_RECONCILIATION, finding_ids, decision_ids)
    return (None, (), ())


class DecisionPolicy:
    """The deterministic authority/ownership/reference/stale gate."""

    def evaluate(
        self,
        request: DecisionRequest,
        *,
        actor: DecisionActor,
        response_kind: str,
        model: ProjectModel,
        ledger: InvestigationDecisionState,
        response_value: Any = None,
        rationale: str | None = None,
        evidence_refs: Sequence[EvidenceAddress] = (),
        source_provenance: SourceProvenance | None = None,
        project_revision: int | None = None,
        existing_requests: Sequence[DecisionRequestRecord] = (),
        existing_decisions: Sequence["HumanDecision"] = (),
        role_verifier: ProjectRoleVerificationPort | None = None,
        source_registry: SourceRegistry | None = None,
        formal_approval_reference: str | None = None,
        supersedes_decision_id: str | None = None,
    ) -> DecisionEvaluation:
        if not isinstance(request, DecisionRequest):
            raise InvestigationRefused(
                "DECISION_REQUEST_INVALID",
                "request must be a DecisionRequest.")
        if not isinstance(actor, DecisionActor):
            raise InvestigationRefused(
                "DECISION_ACTOR_INVALID", "actor must be a DecisionActor.")
        if not isinstance(model, ProjectModel):
            raise InvestigationRefused(
                "MODEL_INVALID", "model must be a ProjectModel.")
        if not isinstance(ledger, InvestigationDecisionState):
            raise InvestigationRefused(
                "DECISION_LEDGER_INVALID",
                "ledger must be an InvestigationDecisionState.")
        if response_kind not in DECISION_RESPONSE_KINDS:
            return _reject(
                request=request,
                code="DECISION_RESPONSE_KIND_INVALID",
                statement=f"unknown response kind {response_kind!r}.")
        revision = (
            request.project_revision if project_revision is None
            else project_revision)
        if not isinstance(revision, int) or isinstance(revision, bool) \
                or revision < 0:
            return _reject(
                request=request,
                code="DECISION_REVISION_INVALID",
                statement="project_revision must be a non-negative integer.")
        if request.project_revision != model.revision:
            code = (
                "STALE_DECISION_REQUEST"
                if request.project_revision < model.revision
                else "FUTURE_DECISION")
            return _reject(
                request=request,
                code=code,
                statement=(
                    f"request revision {request.project_revision} is not the "
                    f"model revision {model.revision}."))
        if revision != model.revision:
            code = (
                "STALE_DECISION" if revision < model.revision
                else "FUTURE_DECISION")
            return _reject(
                request=request,
                code=code,
                statement=(
                    f"decision revision {revision} is not the model revision "
                    f"{model.revision}."))
        evidence = tuple(evidence_refs)
        if any(not isinstance(item, EvidenceAddress) for item in evidence):
            return _reject(
                request=request,
                code="DECISION_EVIDENCE_INVALID",
                statement="every evidence ref must be an EvidenceAddress.")
        if source_provenance is not None and not isinstance(
                source_provenance, SourceProvenance):
            return _reject(
                request=request,
                code="DECISION_PROVENANCE_INVALID",
                statement="source_provenance must be a SourceProvenance.")

        if not terms_compatible(
                request.field, request.category, request.owner,
                request.required_authority):
            return _reject(
                request=request,
                code="DECISION_REQUEST_TERMS_MISMATCH",
                statement=(
                    "the request category/owner/required authority does not "
                    "match the existing field classifier."))
        if response_kind not in request.allowed_response_kinds:
            return _reject(
                request=request,
                code="DECISION_RESPONSE_KIND_NOT_ALLOWED",
                statement=(
                    f"response kind {response_kind!r} is not allowed by the "
                    "decision request."))
        if request.project_id != model.project_id:
            return _reject(
                request=request,
                code="DECISION_PROJECT_MISMATCH",
                statement="the request project is not the model project.")

        registry = (
            source_registry if source_registry is not None
            else DEFAULT_SOURCE_REGISTRY)
        if not isinstance(registry, SourceRegistry):
            raise InvestigationRefused(
                "SOURCE_REGISTRY_INVALID",
                "source_registry must be a SourceRegistry.")
        for address in evidence:
            try:
                address.admit(registry=registry)
            except InvestigationRefused as exc:
                return _reject(
                    request=request,
                    code="DECISION_EVIDENCE_NOT_ADMITTED",
                    statement=str(exc))

        reference_error = _reference_error(request, model, ledger)
        if reference_error is not None:
            return _reject(
                request=request,
                code=reference_error[0],
                statement=reference_error[1])

        verifier = role_verifier if role_verifier is not None \
            else UnavailableProjectRoleVerifier()
        if not hasattr(verifier, "verify_project_role"):
            raise InvestigationRefused(
                "PROJECT_ROLE_VERIFIER_INVALID",
                "role_verifier must implement verify_project_role().")
        verification = verifier.verify_project_role(
            project_id=request.project_id,
            user_id=actor.identity,
            claimed_role=actor.role,
            identity_status=actor.identity_status)
        if not isinstance(verification, ProjectRoleVerification):
            raise InvestigationRefused(
                "PROJECT_ROLE_VERIFICATION_INVALID",
                "the role verifier must return a ProjectRoleVerification.")
        if actor.project_role_verification is not None and (
                actor.project_role_verification != verification):
            return _reject(
                request=request,
                code="DECISION_AUTHORIZATION_FORGED",
                statement=(
                    "the supplied project-role verification does not match the "
                    "fresh trusted verification result."))
        trusted_fabricator = bool(
            verification.verified
            and verification.project_id == request.project_id
            and verification.user_id == actor.identity
            and verification.role == OWNER_FABRICATOR)

        dedupe_key = _decision_dedupe_key(
            request_id=request.request_id,
            actor=actor,
            response_kind=response_kind,
            response_value=response_value,
            evidence=evidence,
            source_provenance=source_provenance,
            supersedes_decision_id=supersedes_decision_id)
        if any(item.dedupe_key == dedupe_key for item in existing_decisions):
            return _reject(
                request=request,
                code="DUPLICATE_DECISION",
                statement=(
                    "the same response, actor and evidence have already been "
                    "recorded."))
        same_request = [
            item for item in existing_decisions
            if item.request_id == request.request_id
            and item.lifecycle_status in (
                LIFECYCLE_RECORDED, LIFECYCLE_REFERRED)]
        if same_request and not any(
                item.decision_id == supersedes_decision_id
                for item in same_request):
            return _reject(
                request=request,
                code="DECISION_ALREADY_RECORDED",
                statement=(
                    "this request already has a recorded decision; a later "
                    "decision must be a new request with a superseded decision "
                    "reference."))

        if response_kind in REFERRAL_RESPONSE_KINDS:
            return DecisionEvaluation(
                accepted=True,
                category=request.category,
                owner=request.owner,
                required_authority=request.required_authority,
                authority_status=AUTHORITY_REFERRED,
                lifecycle_status=LIFECYCLE_REFERRED,
                code="DECISION_REFERRED",
                statement="the respondent referred the question; no decision "
                          "is asserted.",
                further_confirmation_required=True,
                project_role_verification=verification)

        conflict_status, conflicting_findings, conflicting_decisions = (
            _conflict(
                request, model, existing_decisions,
                response_value=response_value,
                category=request.category))

        if request.category == FABRICATOR_DECISION:
            return self._fabricator(
                request=request,
                actor=actor,
                verification=verification,
                trusted_fabricator=trusted_fabricator,
                conflict_status=conflict_status,
                conflicting_findings=conflicting_findings,
                conflicting_decisions=conflicting_decisions)
        if request.category == ENGINEERING_CONFIRMATION:
            return self._engineering(
                request=request,
                actor=actor,
                verification=verification,
                conflict_status=conflict_status,
                conflicting_findings=conflicting_findings,
                conflicting_decisions=conflicting_decisions)
        if request.category == FORMAL_ENGINEERING_APPROVAL:
            return self._formal_approval(
                request=request,
                actor=actor,
                verification=verification,
                formal_approval_reference=formal_approval_reference)
        return self._design_fact(
            request=request,
            actor=actor,
            verification=verification,
            conflict_status=conflict_status,
            conflicting_findings=conflicting_findings,
            conflicting_decisions=conflicting_decisions)

    @staticmethod
    def _fabricator(
        *,
        request: DecisionRequest,
        actor: DecisionActor,
        verification: ProjectRoleVerification,
        trusted_fabricator: bool,
        conflict_status: str | None,
        conflicting_findings: tuple[str, ...],
        conflicting_decisions: tuple[str, ...],
    ) -> DecisionEvaluation:
        if request.field not in MANUFACTURING_FIELDS:
            return _reject(
                request=request,
                code="DECISION_NOT_FABRICATOR_OWNED",
                statement=(
                    f"{request.field!r} is not a fabricator-owned "
                    "manufacturing field."))
        if actor.role != OWNER_FABRICATOR:
            return _reject(
                request=request,
                code="DECISION_AUTHORITY_INVALID",
                statement=(
                    "a fabricator decision requires the fabricator role."))
        if actor.authority_basis not in FABRICATOR_BASES:
            return _reject(
                request=request,
                code="DECISION_AUTHORITY_INVALID",
                statement=(
                    "a fabricator decision requires a fabricator "
                    "interpretation/preference authority basis."))
        if actor.identity_status == IDENTITY_UNVERIFIED_EXTERNAL_RESPONDENT:
            return DecisionEvaluation(
                accepted=True,
                category=request.category,
                owner=request.owner,
                required_authority=request.required_authority,
                authority_status=AUTHORITY_REFERRED,
                lifecycle_status=LIFECYCLE_REFERRED,
                code="DECISION_EXTERNAL_RESPONDENT_NOT_AUTHORITATIVE",
                statement=(
                    "an unverified external respondent may contribute context "
                    "but cannot make an authoritative fabricator decision."),
                further_confirmation_required=True,
                conflict_status=conflict_status,
                conflicting_finding_ids=conflicting_findings,
                conflicting_decision_ids=conflicting_decisions,
                reconciliation_required=bool(conflict_status),
                project_role_verification=verification)
        if actor.identity_status != IDENTITY_AUTHENTICATED_WORKSPACE_MEMBER:
            return DecisionEvaluation(
                accepted=True,
                category=request.category,
                owner=request.owner,
                required_authority=request.required_authority,
                authority_status=AUTHORITY_REFERRED,
                lifecycle_status=LIFECYCLE_REFERRED,
                code="DECISION_IDENTITY_NOT_AUTHENTICATED",
                statement=(
                    "the respondent is not an authenticated workspace member, "
                    "so the response is referred."),
                further_confirmation_required=True,
                conflict_status=conflict_status,
                conflicting_finding_ids=conflicting_findings,
                conflicting_decision_ids=conflicting_decisions,
                reconciliation_required=bool(conflict_status),
                project_role_verification=verification)
        if not trusted_fabricator:
            return DecisionEvaluation(
                accepted=True,
                category=request.category,
                owner=request.owner,
                required_authority=request.required_authority,
                authority_status=AUTHORITY_RECORDED_NOT_AUTHORITATIVE,
                lifecycle_status=LIFECYCLE_RECORDED,
                code="DECISION_PROJECT_ROLE_NOT_VERIFIED",
                statement=(
                    "the identity is authenticated but no trusted server-side "
                    "project-role result establishes the FABRICATOR role for "
                    "this project; the preference is recorded as "
                    "non-authoritative context."),
                further_confirmation_required=True,
                conflict_status=conflict_status,
                conflicting_finding_ids=conflicting_findings,
                conflicting_decision_ids=conflicting_decisions,
                reconciliation_required=bool(conflict_status),
                project_role_verification=verification)
        return DecisionEvaluation(
            accepted=True,
            category=request.category,
            owner=request.owner,
            required_authority=request.required_authority,
            authority_status=AUTHORITY_AUTHORITATIVE,
            lifecycle_status=LIFECYCLE_RECORDED,
            code="DECISION_AUTHORITATIVE_FABRICATOR_PREFERENCE",
            statement=(
                "an authenticated fabricator with a trusted project-role "
                "result recorded an authoritative manufacturing preference."),
            conflict_status=conflict_status,
            conflicting_finding_ids=conflicting_findings,
            conflicting_decision_ids=conflicting_decisions,
            reconciliation_required=bool(conflict_status),
            fabricator_authority_verified=True,
            project_role_verification=verification)

    @staticmethod
    def _engineering(
        *,
        request: DecisionRequest,
        actor: DecisionActor,
        verification: ProjectRoleVerification,
        conflict_status: str | None,
        conflicting_findings: tuple[str, ...],
        conflicting_decisions: tuple[str, ...],
    ) -> DecisionEvaluation:
        if actor.role != OWNER_ENGINEER:
            return _reject(
                request=request,
                code="DECISION_AUTHORITY_INVALID",
                statement="engineering confirmation requires the engineer role.")
        if actor.authority_basis != AUTHORITY_ENGINEER_CONFIRMATION:
            return _reject(
                request=request,
                code="DECISION_AUTHORITY_INVALID",
                statement=(
                    "engineering confirmation requires the engineer "
                    "confirmation authority basis."))
        if actor.identity_status == IDENTITY_UNVERIFIED_EXTERNAL_RESPONDENT:
            return DecisionEvaluation(
                accepted=True,
                category=request.category,
                owner=request.owner,
                required_authority=request.required_authority,
                authority_status=AUTHORITY_REFERRED,
                lifecycle_status=LIFECYCLE_REFERRED,
                code="DECISION_EXTERNAL_RESPONDENT_NOT_AUTHORITATIVE",
                statement=(
                    "an unverified external respondent may contribute context "
                    "but cannot make an engineering confirmation."),
                further_confirmation_required=True,
                conflict_status=conflict_status,
                conflicting_finding_ids=conflicting_findings,
                conflicting_decision_ids=conflicting_decisions,
                reconciliation_required=bool(conflict_status),
                project_role_verification=verification)
        return DecisionEvaluation(
            accepted=True,
            category=request.category,
            owner=request.owner,
            required_authority=request.required_authority,
            authority_status=AUTHORITY_RECORDED_NOT_AUTHORITATIVE,
            lifecycle_status=LIFECYCLE_RECORDED,
            code="DECISION_ENGINEERING_CONFIRMATION_NOT_AUTHORITATIVE",
            statement=(
                "no qualified-engineer credential or authority registry exists, "
                "so the confirmation is recorded as non-authoritative context; "
                "it cannot clear an engineering-approval requirement."),
            further_confirmation_required=True,
            formal_approval_required=request.field in APPROVAL_FIELDS,
            conflict_status=conflict_status,
            conflicting_finding_ids=conflicting_findings,
            conflicting_decision_ids=conflicting_decisions,
            reconciliation_required=bool(conflict_status),
            project_role_verification=verification)

    @staticmethod
    def _formal_approval(
        *,
        request: DecisionRequest,
        actor: DecisionActor,
        verification: ProjectRoleVerification,
        formal_approval_reference: str | None,
    ) -> DecisionEvaluation:
        if actor.role != OWNER_ENGINEER:
            return _reject(
                request=request,
                code="DECISION_AUTHORITY_INVALID",
                statement=(
                    "formal engineering approval requires the engineer role."))
        if actor.authority_basis != AUTHORITY_ENGINEER_APPROVAL:
            return _reject(
                request=request,
                code="DECISION_AUTHORITY_INVALID",
                statement=(
                    "formal engineering approval requires the formal engineer "
                    "approval authority basis."))
        if actor.identity_status == IDENTITY_UNVERIFIED_EXTERNAL_RESPONDENT:
            return DecisionEvaluation(
                accepted=True,
                category=request.category,
                owner=request.owner,
                required_authority=request.required_authority,
                authority_status=AUTHORITY_REFERRED,
                lifecycle_status=LIFECYCLE_REFERRED,
                code="DECISION_EXTERNAL_RESPONDENT_NOT_AUTHORITATIVE",
                statement=(
                    "an unverified external respondent cannot record a formal "
                    "approval reference."),
                further_confirmation_required=True,
                formal_approval_required=True,
                project_role_verification=verification)
        if not _text(formal_approval_reference):
            return DecisionEvaluation(
                accepted=True,
                category=request.category,
                owner=request.owner,
                required_authority=request.required_authority,
                authority_status=AUTHORITY_REFERRED,
                lifecycle_status=LIFECYCLE_REFERRED,
                code="DECISION_FORMAL_APPROVAL_REFERENCE_REQUIRED",
                statement=(
                    "a G1.4 formal-approval reference is required; no approval "
                    "is granted by this record."),
                further_confirmation_required=True,
                formal_approval_required=True,
                project_role_verification=verification)
        return DecisionEvaluation(
            accepted=True,
            category=request.category,
            owner=request.owner,
            required_authority=request.required_authority,
            authority_status=AUTHORITY_RECORDED_NOT_AUTHORITATIVE,
            lifecycle_status=LIFECYCLE_RECORDED,
            code="DECISION_FORMAL_APPROVAL_RECORDED_NOT_APPROVAL",
            statement=(
                "the formal-approval reference is recorded as context.  It is "
                "not an approval and it grants no fabrication permission; G1.4 "
                "remains the only permission path."),
            further_confirmation_required=True,
            formal_approval_required=True,
            formal_approval_reference=formal_approval_reference,
            project_role_verification=verification)

    @staticmethod
    def _design_fact(
        *,
        request: DecisionRequest,
        actor: DecisionActor,
        verification: ProjectRoleVerification,
        conflict_status: str | None,
        conflicting_findings: tuple[str, ...],
        conflicting_decisions: tuple[str, ...],
    ) -> DecisionEvaluation:
        if actor.role == OWNER_FABRICATOR:
            return DecisionEvaluation(
                accepted=True,
                category=request.category,
                owner=request.owner,
                required_authority=request.required_authority,
                authority_status=AUTHORITY_REFERRED,
                lifecycle_status=LIFECYCLE_REFERRED,
                code="DECISION_FABRICATOR_CANNOT_DECIDE_DESIGN_FACT",
                statement=(
                    "a fabricator cannot decide a design fact, quantity, "
                    "identity or engineering approval; the matter is referred."),
                further_confirmation_required=True,
                conflict_status=conflict_status,
                conflicting_finding_ids=conflicting_findings,
                conflicting_decision_ids=conflicting_decisions,
                reconciliation_required=bool(conflict_status),
                project_role_verification=verification)
        if actor.identity_status == IDENTITY_UNVERIFIED_EXTERNAL_RESPONDENT:
            return DecisionEvaluation(
                accepted=True,
                category=request.category,
                owner=request.owner,
                required_authority=request.required_authority,
                authority_status=AUTHORITY_REFERRED,
                lifecycle_status=LIFECYCLE_REFERRED,
                code="DECISION_EXTERNAL_RESPONDENT_NOT_AUTHORITATIVE",
                statement=(
                    "an unverified external respondent may contribute context "
                    "but cannot decide a design fact."),
                further_confirmation_required=True,
                conflict_status=conflict_status,
                conflicting_finding_ids=conflicting_findings,
                conflicting_decision_ids=conflicting_decisions,
                reconciliation_required=bool(conflict_status),
                project_role_verification=verification)
        return DecisionEvaluation(
            accepted=True,
            category=request.category,
            owner=request.owner,
            required_authority=request.required_authority,
            authority_status=AUTHORITY_RECORDED_NOT_AUTHORITATIVE,
            lifecycle_status=LIFECYCLE_RECORDED,
            code="DECISION_DESIGN_FACT_CONTEXT_ONLY",
            statement=(
                "a human response about a design fact is recorded as context.  "
                "Only admitted original design evidence or a source-supported "
                "derivation can establish the fact; this decision cannot promote "
                "an inference or unresolved value to FACT."),
            further_confirmation_required=True,
            conflict_status=conflict_status,
            conflicting_finding_ids=conflicting_findings,
            conflicting_decision_ids=conflicting_decisions,
            reconciliation_required=bool(conflict_status),
            project_role_verification=verification)


def _decision_dedupe_key(
    *,
    request_id: str,
    actor: DecisionActor,
    response_kind: str,
    response_value: Any,
    evidence: Sequence[EvidenceAddress],
    source_provenance: SourceProvenance | None,
    supersedes_decision_id: str | None,
) -> tuple[str, ...]:
    return (
        request_id,
        actor.fingerprint,
        response_kind,
        canonical_json(response_value),
        ",".join(sorted(item.address_id for item in evidence)),
        canonical_json(
            source_provenance.as_mapping() if source_provenance else None),
        supersedes_decision_id or "",
    )


# ---------------------------------------------------------------------------
# Human decision record
# ---------------------------------------------------------------------------
@dataclasses.dataclass(frozen=True)
class HumanDecision:
    """One immutable record of what a respondent said."""

    request_id: str
    project_id: str
    entity_id: str
    field: str
    category: str
    owner: str
    required_authority: str | None
    actor: DecisionActor
    response_kind: str
    project_revision: int
    response_value: Any = None
    rationale: str | None = None
    evidence_refs: tuple[EvidenceAddress, ...] = ()
    source_provenance: SourceProvenance | None = None
    originating_finding_ids: tuple[str, ...] = ()
    challenge_id: str | None = None
    contradiction_case_id: str | None = None
    escalation_id: str | None = None
    decided_at: str | None = None
    lifecycle_status: str = LIFECYCLE_RECORDED
    authority_status: str = AUTHORITY_RECORDED_NOT_AUTHORITATIVE
    evaluation_code: str = ""
    evaluation_statement: str = ""
    refusal_code: str | None = None
    refusal_statement: str | None = None
    further_confirmation_required: bool = False
    formal_approval_required: bool = False
    formal_approval_reference: str | None = None
    conflict_status: str | None = None
    conflicting_finding_ids: tuple[str, ...] = ()
    conflicting_decision_ids: tuple[str, ...] = ()
    reconciliation_required: bool = False
    fabricator_authority_verified: bool = False
    approval_status: str = APPROVAL_NOT_AN_APPROVAL
    fabrication_permission_granted: bool = False
    supersedes_decision_id: str | None = None
    superseded_by_decision_id: str | None = None
    audit_event_id: str | None = None
    decision_id: str = ""

    def __post_init__(self) -> None:
        for name in ("evidence_refs", "originating_finding_ids",
                     "conflicting_finding_ids", "conflicting_decision_ids"):
            object.__setattr__(self, name, tuple(getattr(self, name)))
        for name in ("request_id", "project_id", "entity_id", "field"):
            if not _text(getattr(self, name)):
                raise InvestigationRefused(
                    "DECISION_RECORD_INCOMPLETE", f"{name} is required.")
        if self.category not in DECISION_CATEGORIES:
            raise InvestigationRefused(
                "DECISION_CATEGORY_INVALID",
                f"unknown decision category {self.category!r}.")
        if self.owner not in DECISION_OWNERS:
            raise InvestigationRefused(
                "DECISION_OWNER_INVALID",
                f"unknown decision owner {self.owner!r}.")
        if self.required_authority is not None and (
                self.required_authority not in AUTHORITY_CLASSES):
            raise InvestigationRefused(
                "DECISION_AUTHORITY_INVALID",
                f"unknown required authority {self.required_authority!r}.")
        if not isinstance(self.actor, DecisionActor):
            raise InvestigationRefused(
                "DECISION_ACTOR_INVALID", "actor must be a DecisionActor.")
        if self.response_kind not in DECISION_RESPONSE_KINDS:
            raise InvestigationRefused(
                "DECISION_RESPONSE_KIND_INVALID",
                f"unknown response kind {self.response_kind!r}.")
        if not isinstance(self.project_revision, int) or isinstance(
                self.project_revision, bool) or self.project_revision < 0:
            raise InvestigationRefused(
                "DECISION_REVISION_INVALID",
                "project_revision must be a non-negative integer.")
        if self.lifecycle_status not in DECISION_LIFECYCLE_STATUSES:
            raise InvestigationRefused(
                "DECISION_LIFECYCLE_INVALID",
                f"unknown lifecycle status {self.lifecycle_status!r}.")
        if self.authority_status not in DECISION_AUTHORITY_STATUSES:
            raise InvestigationRefused(
                "DECISION_AUTHORITY_STATUS_INVALID",
                f"unknown authority status {self.authority_status!r}.")
        if any(not isinstance(item, EvidenceAddress)
               for item in self.evidence_refs):
            raise InvestigationRefused(
                "DECISION_EVIDENCE_INVALID",
                "every evidence ref must be an EvidenceAddress.")
        if self.source_provenance is not None and not isinstance(
                self.source_provenance, SourceProvenance):
            raise InvestigationRefused(
                "DECISION_PROVENANCE_INVALID",
                "source_provenance must be a SourceProvenance.")
        for name in (
                "rationale", "challenge_id", "contradiction_case_id",
                "escalation_id", "decided_at", "formal_approval_reference",
                "supersedes_decision_id", "superseded_by_decision_id",
                "audit_event_id"):
            value = getattr(self, name)
            if value is not None and not _text(value):
                raise InvestigationRefused(
                    "DECISION_RECORD_INCOMPLETE",
                    f"{name} must be non-empty when supplied.")
        for name in ("further_confirmation_required",
                     "formal_approval_required", "reconciliation_required",
                     "fabricator_authority_verified"):
            if not isinstance(getattr(self, name), bool):
                raise InvestigationRefused(
                    "DECISION_RECORD_INVALID", f"{name} must be a bool.")
        # The approval/permission boundary is structural: a decision record can
        # never assert an approval or a fabrication permission.
        if self.approval_status != APPROVAL_NOT_AN_APPROVAL:
            raise InvestigationRefused(
                "DECISION_PERMISSION_FORBIDDEN",
                "a human decision record is never an approval.")
        if self.fabrication_permission_granted is not False:
            raise InvestigationRefused(
                "DECISION_PERMISSION_FORBIDDEN",
                "a human decision record never grants fabrication permission.")
        if self.lifecycle_status == LIFECYCLE_REJECTED and (
                not _text(self.refusal_code)
                or not _text(self.refusal_statement)):
            raise InvestigationRefused(
                "DECISION_RECORD_INVALID",
                "a rejected decision needs its refusal code and statement.")
        if self.lifecycle_status != LIFECYCLE_REJECTED and (
                self.refusal_code is not None
                or self.refusal_statement is not None):
            raise InvestigationRefused(
                "DECISION_RECORD_INVALID",
                "only a rejected decision carries a refusal.")
        if self.authority_status == AUTHORITY_AUTHORITATIVE:
            if self.category != FABRICATOR_DECISION:
                raise InvestigationRefused(
                    "DECISION_AUTHORITY_INVALID",
                    "only a fabricator decision can be authoritative.")
            if self.owner != OWNER_FABRICATOR:
                raise InvestigationRefused(
                    "DECISION_AUTHORITY_INVALID",
                    "an authoritative decision must be fabricator-owned.")
            if self.field not in MANUFACTURING_FIELDS:
                raise InvestigationRefused(
                    "DECISION_NOT_FABRICATOR_OWNED",
                    "an authoritative decision must be on a "
                    "fabricator-owned manufacturing field.")
            if self.lifecycle_status != LIFECYCLE_RECORDED:
                raise InvestigationRefused(
                    "DECISION_AUTHORITY_INVALID",
                    "an authoritative decision must be recorded.")
            if self.actor.identity_status != (
                    IDENTITY_AUTHENTICATED_WORKSPACE_MEMBER):
                raise InvestigationRefused(
                    "DECISION_AUTHORITY_INVALID",
                    "an authoritative decision needs an authenticated "
                    "workspace identity.")
            if self.actor.role != OWNER_FABRICATOR:
                raise InvestigationRefused(
                    "DECISION_AUTHORITY_INVALID",
                    "an authoritative decision needs the fabricator role.")
            if not self.fabricator_authority_verified:
                raise InvestigationRefused(
                    "DECISION_AUTHORITY_INVALID",
                    "an authoritative decision needs trusted project-role "
                    "verification.")
            if self.actor.project_role_verification is None or (
                    not self.actor.project_role_verification.verified
                    or self.actor.project_role_verification.role
                    != OWNER_FABRICATOR
                    or self.actor.project_role_verification.project_id
                    != self.project_id):
                raise InvestigationRefused(
                    "DECISION_AUTHORITY_INVALID",
                    "an authoritative decision needs a matching trusted "
                    "project-role result.")
        if self.supersedes_decision_id == self.decision_id:
            raise InvestigationRefused(
                "DECISION_RECORD_INVALID", "a decision cannot supersede itself.")
        if self.superseded_by_decision_id == self.decision_id:
            raise InvestigationRefused(
                "DECISION_RECORD_INVALID",
                "a decision cannot be superseded by itself.")
        if not self.decision_id:
            object.__setattr__(self, "decision_id", identity(
                "HD",
                self.request_id,
                self.project_id,
                self.entity_id,
                self.field,
                self.category,
                self.owner,
                self.required_authority or "",
                self.actor.fingerprint,
                canonical_json(
                    self.actor.project_role_verification.as_mapping()
                    if self.actor.project_role_verification is not None
                    else None),
                self.response_kind,
                canonical_json(self.response_value),
                self.rationale or "",
                tuple(item.address_id for item in self.evidence_refs),
                canonical_json(
                    self.source_provenance.as_mapping()
                    if self.source_provenance is not None else None),
                self.originating_finding_ids,
                self.challenge_id or "",
                self.contradiction_case_id or "",
                self.escalation_id or "",
                self.project_revision,
                self.decided_at or "",
                self.lifecycle_status,
                self.authority_status,
                self.supersedes_decision_id or "",
            ))

    @property
    def dedupe_key(self) -> tuple[str, ...]:
        return _decision_dedupe_key(
            request_id=self.request_id,
            actor=self.actor,
            response_kind=self.response_kind,
            response_value=self.response_value,
            evidence=self.evidence_refs,
            source_provenance=self.source_provenance,
            supersedes_decision_id=self.supersedes_decision_id)

    @property
    def authoritative(self) -> bool:
        return self.authority_status == AUTHORITY_AUTHORITATIVE

    def as_mapping(self) -> dict[str, Any]:
        return {
            "decision_id": self.decision_id,
            "request_id": self.request_id,
            "project_id": self.project_id,
            "entity_id": self.entity_id,
            "field": self.field,
            "category": self.category,
            "owner": self.owner,
            "required_authority": self.required_authority,
            "actor": self.actor.as_mapping(),
            "response_kind": self.response_kind,
            "response_value": self.response_value,
            "rationale": self.rationale,
            "evidence_refs": [
                item.as_mapping() for item in self.evidence_refs],
            "source_provenance": (
                self.source_provenance.as_mapping()
                if self.source_provenance is not None else None),
            "originating_finding_ids": list(self.originating_finding_ids),
            "challenge_id": self.challenge_id,
            "contradiction_case_id": self.contradiction_case_id,
            "escalation_id": self.escalation_id,
            "project_revision": self.project_revision,
            "decided_at": self.decided_at,
            "lifecycle_status": self.lifecycle_status,
            "authority_status": self.authority_status,
            "evaluation_code": self.evaluation_code,
            "evaluation_statement": self.evaluation_statement,
            "refusal_code": self.refusal_code,
            "refusal_statement": self.refusal_statement,
            "further_confirmation_required": (
                self.further_confirmation_required),
            "formal_approval_required": self.formal_approval_required,
            "formal_approval_reference": self.formal_approval_reference,
            "conflict_status": self.conflict_status,
            "conflicting_finding_ids": list(self.conflicting_finding_ids),
            "conflicting_decision_ids": list(self.conflicting_decision_ids),
            "reconciliation_required": self.reconciliation_required,
            "fabricator_authority_verified": (
                self.fabricator_authority_verified),
            "approval_status": self.approval_status,
            "fabrication_permission_granted": (
                self.fabrication_permission_granted),
            "supersedes_decision_id": self.supersedes_decision_id,
            "superseded_by_decision_id": self.superseded_by_decision_id,
            "audit_event_id": self.audit_event_id,
            "dedupe_key": list(self.dedupe_key),
        }


# ---------------------------------------------------------------------------
# Public builders
# ---------------------------------------------------------------------------
def request_decision(
    *,
    project_id: str,
    entity_id: str,
    field: str,
    question: str,
    why_blocking: str,
    project_revision: int,
    title: str | None = None,
    evidence_refs: Sequence[EvidenceAddress] = (),
    originating_finding_ids: Sequence[str] = (),
    challenge_id: str | None = None,
    contradiction_case_id: str | None = None,
    escalation_id: str | None = None,
    allowed_response_kinds: Sequence[str] | None = None,
    evidence_requirement: str | None = None,
    category: str | None = None,
) -> DecisionRequest:
    """Create a fabricator-first or referred decision request.

    For a fabricator-owned manufacturing field the request is created directly
    as ``FABRICATOR_DECISION``; no signed engineer response is a prerequisite.
    For any other field no fabricator request is created.  A design field may
    explicitly request an ``ENGINEERING_CONFIRMATION`` context request.
    """
    terms = terms_for_category(field, category)
    kinds = tuple(allowed_response_kinds) if allowed_response_kinds is not None \
        else terms.allowed_response_kinds
    return DecisionRequest(
        project_id=project_id,
        entity_id=entity_id,
        field=field,
        category=terms.category,
        owner=terms.owner,
        required_authority=terms.required_authority,
        question=question,
        project_revision=project_revision,
        title=title,
        why_blocking=why_blocking,
        evidence_refs=tuple(evidence_refs),
        originating_finding_ids=tuple(originating_finding_ids),
        challenge_id=challenge_id,
        contradiction_case_id=contradiction_case_id,
        escalation_id=escalation_id,
        allowed_response_kinds=kinds,
        evidence_requirement=evidence_requirement,
        fabricator_first=terms.fabricator_first)


def record_decision(
    request: DecisionRequest,
    *,
    actor: DecisionActor,
    response_kind: str,
    model: ProjectModel,
    ledger: InvestigationDecisionState,
    response_value: Any = None,
    rationale: str | None = None,
    evidence_refs: Sequence[EvidenceAddress] = (),
    source_provenance: SourceProvenance | None = None,
    project_revision: int | None = None,
    existing_requests: Sequence[DecisionRequestRecord] = (),
    existing_decisions: Sequence[HumanDecision] = (),
    decided_at: str | None = None,
    role_verifier: ProjectRoleVerificationPort | None = None,
    source_registry: SourceRegistry | None = None,
    formal_approval_reference: str | None = None,
    supersedes_decision_id: str | None = None,
) -> HumanDecision:
    """Evaluate and build one immutable decision record.

    This is the documented construction path.  The transaction re-runs the same
    policy and requires an exact match, so a directly constructed record cannot
    bypass it.
    """
    evaluation = DecisionPolicy().evaluate(
        request,
        actor=actor,
        response_kind=response_kind,
        model=model,
        ledger=ledger,
        response_value=response_value,
        rationale=rationale,
        evidence_refs=evidence_refs,
        source_provenance=source_provenance,
        project_revision=project_revision,
        existing_requests=existing_requests,
        existing_decisions=existing_decisions,
        role_verifier=role_verifier,
        source_registry=source_registry,
        formal_approval_reference=formal_approval_reference,
        supersedes_decision_id=supersedes_decision_id)
    stored_actor = dataclasses.replace(
        actor, project_role_verification=evaluation.project_role_verification)
    return HumanDecision(
        request_id=request.request_id,
        project_id=request.project_id,
        entity_id=request.entity_id,
        field=request.field,
        category=evaluation.category,
        owner=evaluation.owner,
        required_authority=evaluation.required_authority,
        actor=stored_actor,
        response_kind=response_kind,
        project_revision=(
            request.project_revision if project_revision is None
            else project_revision),
        response_value=response_value,
        rationale=rationale,
        evidence_refs=tuple(evidence_refs),
        source_provenance=source_provenance,
        originating_finding_ids=tuple(request.originating_finding_ids),
        challenge_id=request.challenge_id,
        contradiction_case_id=request.contradiction_case_id,
        escalation_id=request.escalation_id,
        decided_at=decided_at,
        lifecycle_status=evaluation.lifecycle_status,
        authority_status=evaluation.authority_status,
        evaluation_code=evaluation.code,
        evaluation_statement=evaluation.statement,
        refusal_code=evaluation.refusal_code,
        refusal_statement=evaluation.refusal_statement,
        further_confirmation_required=(
            evaluation.further_confirmation_required),
        formal_approval_required=evaluation.formal_approval_required,
        formal_approval_reference=evaluation.formal_approval_reference,
        conflict_status=evaluation.conflict_status,
        conflicting_finding_ids=evaluation.conflicting_finding_ids,
        conflicting_decision_ids=evaluation.conflicting_decision_ids,
        reconciliation_required=evaluation.reconciliation_required,
        fabricator_authority_verified=(
            evaluation.fabricator_authority_verified),
        supersedes_decision_id=supersedes_decision_id)


def refer_decision(
    request: DecisionRequest,
    *,
    actor: DecisionActor,
    model: ProjectModel,
    ledger: InvestigationDecisionState,
    rationale: str | None = None,
    evidence_refs: Sequence[EvidenceAddress] = (),
    source_provenance: SourceProvenance | None = None,
    project_revision: int | None = None,
    existing_requests: Sequence[DecisionRequestRecord] = (),
    existing_decisions: Sequence[HumanDecision] = (),
    decided_at: str | None = None,
    role_verifier: ProjectRoleVerificationPort | None = None,
    source_registry: SourceRegistry | None = None,
) -> HumanDecision:
    """Record an explicit referral (no decision is asserted)."""
    return record_decision(
        request,
        actor=actor,
        response_kind=RESPONSE_REFER_TO_ENGINEER,
        model=model,
        ledger=ledger,
        rationale=rationale,
        evidence_refs=evidence_refs,
        source_provenance=source_provenance,
        project_revision=project_revision,
        existing_requests=existing_requests,
        existing_decisions=existing_decisions,
        decided_at=decided_at,
        role_verifier=role_verifier,
        source_registry=source_registry)


def evaluate_decision(
    request: DecisionRequest,
    *,
    actor: DecisionActor,
    response_kind: str,
    model: ProjectModel,
    ledger: InvestigationDecisionState,
    **kwargs: Any,
) -> DecisionEvaluation:
    """Convenience wrapper around the default ``DecisionPolicy``."""
    return DecisionPolicy().evaluate(
        request,
        actor=actor,
        response_kind=response_kind,
        model=model,
        ledger=ledger,
        **kwargs)


def confirmation_from_decision(
    decision: HumanDecision,
    *,
    field: str | None = None,
    value: Any = None,
    source_reference: str | None = None,
    confirmed_on: str | None = None,
) -> ConfirmationRecord:
    """Map a recorded human decision to an M2.0 confirmation record.

    The record is valid only when the actor's *trusted* project-role
    verification says the person holds the relevant role for this project.  A
    caller-supplied role, a signature flag or a document reference is not
    authority on its own.  In production the only verifier is
    ``UnavailableProjectRoleVerifier`` (``PROJECT_ROLE_AUTHORITY_ESTABLISHED``
    is False), so this function yields an invalid record, not a confirmed fact.

    M2.0.1 — authority requires the opaque verifier-issued token on
    ``ProjectRoleVerification``; a hand-built ``verified=True`` verification
    without it is untrusted.  The record is bound to ``decision.project_id``
    and ``decision.entity_id``.  A caller-supplied ``field``/``value`` override
    that differs from the decision is refused, and a decision with no response
    value cannot be confirmed.
    """
    if not isinstance(decision, HumanDecision):
        raise ConfirmationRefused(
            "CONFIRMATION_DECISION_INVALID",
            "decision must be a HumanDecision.")
    if decision.lifecycle_status != LIFECYCLE_RECORDED:
        raise ConfirmationRefused(
            "CONFIRMATION_DECISION_NOT_RECORDED",
            "only a recorded decision can support a confirmation.")
    if decision.category not in (
            ENGINEERING_CONFIRMATION, FORMAL_ENGINEERING_APPROVAL,
            FABRICATOR_DECISION):
        raise ConfirmationRefused(
            "CONFIRMATION_CATEGORY_INVALID",
            "only engineering confirmation/approval or a fabricator decision "
            "can support a confirmation.")

    actor = decision.actor
    verification = actor.project_role_verification
    expected_role = (
        OWNER_FABRICATOR if decision.category == FABRICATOR_DECISION
        else (OWNER_ENGINEER, OWNER_DESIGNER))
    allowed_roles = (
        (expected_role,) if isinstance(expected_role, str) else expected_role)
    if actor.role not in allowed_roles:
        raise ConfirmationRefused(
            "CONFIRMATION_ROLE_MISMATCH",
            f"the {decision.category} record requires one of "
            f"{list(allowed_roles)} (got {actor.role!r}).")

    role_verified = bool(
        verification is not None
        and verification.verified
        and verification.authority_trusted
        and verification.project_id == decision.project_id
        and verification.role == actor.role
        and verification.user_id == actor.identity)
    if decision.category == FABRICATOR_DECISION:
        role_verified = role_verified and (
            decision.authority_status == AUTHORITY_AUTHORITATIVE)

    authority_reference = None
    authority_basis = "NONE"
    if verification is not None:
        authority_reference = verification.authority_reference
        authority_basis = verification.verification_basis or "NONE"
    if decision.formal_approval_reference:
        authority_reference = authority_reference or decision.formal_approval_reference
        if _text(authority_basis) is None or authority_basis.casefold() == "none":
            authority_basis = "FORMAL_APPROVAL_REFERENCE_RECORDED"

    # M2.0.1 — the caller may not use a field/value override to confirm
    # something the decision itself did not say.
    resolved_field = decision.field if field is None else field
    if resolved_field != decision.field:
        raise ConfirmationRefused(
            "CONFIRMATION_FIELD_MISMATCH",
            f"confirmation field {resolved_field!r} does not match the "
            f"decision field {decision.field!r}.")
    resolved_value = (
        decision.response_value if value is None else value)
    if not confirmation_values_match(resolved_value, decision.response_value):
        raise ConfirmationRefused(
            "CONFIRMATION_VALUE_MISMATCH",
            "the confirmation value does not match the decision response.")
    if resolved_value is None:
        raise ConfirmationRefused(
            "CONFIRMATION_VALUE_REQUIRED",
            "a decision with no response value cannot support a confirmation.")

    source = source_reference
    if source is None and decision.source_provenance is not None:
        source = decision.source_provenance.document_reference
    if not _text(source):
        raise ConfirmationRefused(
            "CONFIRMATION_SOURCE_REQUIRED",
            "a confirmation record needs a source reference.")

    when = confirmed_on or decision.decided_at
    if not _text(when):
        raise ConfirmationRefused(
            "CONFIRMATION_DATE_REQUIRED",
            "a confirmation record needs a date.")

    record = ConfirmationRecord(
        field=resolved_field,
        value=resolved_value,
        confirmed_by=actor.identity,
        role=actor.role,
        confirmed_on=when,
        source_reference=source,
        project_id=decision.project_id,
        entity_id=decision.entity_id,
        authority_reference=authority_reference,
        authority_verified=role_verified,
        authority_basis=authority_basis,
        identity_status=actor.identity_status,
        note=decision.rationale)
    # The seal is issued for this record's exact content; any later change to
    # any field (dataclasses.replace, copy-and-edit) leaves it untrusted.
    return _seal_confirmation(record) if role_verified else record


# ---------------------------------------------------------------------------
# Pure Slice 3 intent — never executed here
# ---------------------------------------------------------------------------
@dataclasses.dataclass(frozen=True)
class DecisionReinvestigationPlan:
    """A pure plan for a later Slice 3 targeted re-investigation.

    It creates no ``InvestigationRequest``, calls no coordinator and executes
    nothing.  Every release gate and permission is false.
    """

    project_id: str
    entity_id: str
    field: str
    request_id: str
    decision_id: str
    reason: str
    authority_status: str
    affected_fields: tuple[str, ...] = ()
    evidence_to_seek: tuple[str, ...] = ()
    required_authority: str | None = None
    reconsideration_required: bool = True
    executes_investigation: bool = False
    release_gates_satisfied: bool = False
    approval_status: str = APPROVAL_NOT_AN_APPROVAL
    fabrication_permission_granted: bool = False

    def __post_init__(self) -> None:
        for name in ("affected_fields", "evidence_to_seek"):
            object.__setattr__(self, name, tuple(getattr(self, name)))
        for name in ("project_id", "entity_id", "field", "request_id",
                     "decision_id", "reason"):
            if not _text(getattr(self, name)):
                raise InvestigationRefused(
                    "DECISION_REINVESTIGATION_INVALID",
                    f"{name} is required.")
        if self.approval_status != APPROVAL_NOT_AN_APPROVAL:
            raise InvestigationRefused(
                "DECISION_PERMISSION_FORBIDDEN",
                "a reinvestigation plan is not an approval.")
        if self.fabrication_permission_granted is not False:
            raise InvestigationRefused(
                "DECISION_PERMISSION_FORBIDDEN",
                "a reinvestigation plan never grants fabrication permission.")
        if self.executes_investigation or self.release_gates_satisfied:
            raise InvestigationRefused(
                "DECISION_REINVESTIGATION_EXECUTES",
                "a Slice 2 plan is intent only and cannot execute or release.")

    def as_mapping(self) -> dict[str, Any]:
        return {
            "project_id": self.project_id,
            "entity_id": self.entity_id,
            "field": self.field,
            "request_id": self.request_id,
            "decision_id": self.decision_id,
            "reason": self.reason,
            "authority_status": self.authority_status,
            "affected_fields": list(self.affected_fields),
            "evidence_to_seek": list(self.evidence_to_seek),
            "required_authority": self.required_authority,
            "reconsideration_required": self.reconsideration_required,
            "executes_investigation": self.executes_investigation,
            "release_gates_satisfied": self.release_gates_satisfied,
            "approval_status": self.approval_status,
            "fabrication_permission_granted": (
                self.fabrication_permission_granted),
        }


def plan_reinvestigation(
    decision: HumanDecision,
) -> DecisionReinvestigationPlan | None:
    """Return a pure reinvestigation plan for a recorded/referred decision."""
    if not isinstance(decision, HumanDecision):
        raise InvestigationRefused(
            "DECISION_RECORD_INVALID", "decision must be a HumanDecision.")
    if decision.lifecycle_status == LIFECYCLE_REJECTED:
        return None
    if decision.authority_status == AUTHORITY_AUTHORITATIVE:
        reason = (
            "consume the authoritative fabricator manufacturing preference in "
            "a later targeted re-investigation; Slice 2 executes nothing.")
        evidence = ("fabricator manufacturing preference",)
    elif decision.category == FORMAL_ENGINEERING_APPROVAL:
        reason = (
            "seek a G1.4 formal engineering approval reference; Slice 2 records "
            "context only.")
        evidence = ("G1.4 formal engineering approval",)
    elif decision.category == ENGINEERING_CONFIRMATION:
        reason = (
            "seek qualified engineering confirmation through an established "
            "authority model; the recorded response is not authoritative.")
        evidence = ("qualified engineering confirmation",)
    elif decision.authority_status == AUTHORITY_REFERRED:
        reason = (
            "route the question to the appropriate design/engineering/source "
            "authority; no decision was asserted.")
        evidence = ("admitted design evidence",)
    else:
        reason = (
            "seek admitted original design evidence or a source-supported "
            "derivation; a human response cannot establish a design fact.")
        evidence = ("admitted original design evidence",)
    return DecisionReinvestigationPlan(
        project_id=decision.project_id,
        entity_id=decision.entity_id,
        field=decision.field,
        request_id=decision.request_id,
        decision_id=decision.decision_id,
        reason=reason,
        authority_status=decision.authority_status,
        affected_fields=(decision.field,),
        evidence_to_seek=evidence,
        required_authority=decision.required_authority)
