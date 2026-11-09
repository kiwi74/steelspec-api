"""G1.6.1 — revisioned structural project model.

An immutable, revisioned model over the investigation contracts.  It merges
findings into canonical project fields using the existing seven-status
vocabulary and the G1.5 FACT+INFERENCE semantics.  It contains no engine
registry, no engine port and no coordinator.

Evidence status and investigation outcome are separate:
``UNRESOLVED``/``ENGINEERING_APPROVAL_REQUIRED`` are field statuses;
``EVIDENCE_EXHAUSTED`` is an investigation outcome recorded in the event
history.
"""
from __future__ import annotations

import dataclasses
import hashlib
from collections.abc import Mapping, Sequence
from typing import Any

from app.cad_engine.evidence_promotion import (
    AUTHORITY_CONFLICTED,
    AUTHORITY_DERIVED,
    AUTHORITY_ENGINEER_APPROVAL,
    AUTHORITY_ENGINEER_CONFIRMATION,
    AUTHORITY_MISSING,
    AUTHORITY_REFERRAL,
    AUTHORITY_SOURCE_SUPPORTED,
)
from app.cad_engine.field_evidence_status import (
    CONFLICTED,
    DECIDED_STATUSES,
    DERIVED,
    ENGINEERING_APPROVAL_REQUIRED,
    FACT,
    INFERENCE,
    NOT_ESTABLISHED,
    UNRESOLVED,
    validate_status,
)
from app.cad_engine.investigation_contracts import (
    AUTHORITY_CLASSES,
    AUTHORITY_VERIFICATION,
    AUTO_MERGE_FORBIDDEN_ALIAS_TYPES,
    EVIDENCE_EXAMINED,
    EVIDENCE_INVENTORY_STATES,
    EVIDENCE_NOT_PRESENT,
    EVIDENCE_UNEXAMINED,
    ENTITY_TYPES,
    EVENT_FINDING,
    INVESTIGATION_OUTCOMES,
    InvestigationEvent,
    InvestigationRefused,
    OUTCOME_EVENT_KINDS,
    PROJECT_SCHEMA,
    Contradiction,
    EntityAlias,
    Escalation,
    EvidenceAddress,
    Finding,
    canonical_json,
)

__all__ = [
    "ProjectField",
    "ProjectEntity",
    "EvidenceInventoryEntry",
    "EvidenceInventory",
    "ProjectModel",
    "merge_field_findings",
    "apply_finding",
    "apply_event",
    "model_digest",
    "history_digest",
]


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


def _values_agree(left: Any, right: Any) -> bool:
    return _canonical_value(left) == _canonical_value(right)


def _digest(value: Any) -> str:
    return hashlib.sha256(canonical_json(value).encode("utf-8")).hexdigest()


def _sorted_findings(findings: Sequence[Finding]) -> tuple[Finding, ...]:
    return tuple(sorted(findings, key=lambda item: item.finding_id))


def _unique(values: Sequence[Any], *, name: str) -> tuple[Any, ...]:
    result = tuple(values)
    if len(set(result)) != len(result):
        raise InvestigationRefused(
            "DUPLICATE_VALUE", f"{name} contains a duplicate value.")
    return result


def _finding_ids(findings: Sequence[Finding]) -> tuple[str, ...]:
    return tuple(item.finding_id for item in _sorted_findings(findings))


def _evidence(
    findings: Sequence[Finding],
) -> tuple[EvidenceAddress, ...]:
    found: dict[str, EvidenceAddress] = {}
    for finding in findings:
        for address in finding.evidence:
            found[address.address_id] = address
    return tuple(found[key] for key in sorted(found))


def _authority_for_status(
    status: str, decisive: Finding | None, findings: Sequence[Finding],
) -> str:
    if status == CONFLICTED:
        return AUTHORITY_CONFLICTED
    if status == ENGINEERING_APPROVAL_REQUIRED:
        return AUTHORITY_REFERRAL
    if status == NOT_ESTABLISHED:
        return AUTHORITY_MISSING
    if decisive is not None:
        return decisive.authority_class
    if findings:
        return findings[0].authority_class
    return AUTHORITY_MISSING


def _unit_conflict(findings: Sequence[Finding]) -> bool:
    units = {
        item.unit for item in findings
        if item.value is not None and item.unit is not None}
    return len(units) > 1


def _status_summary(status: str, findings: Sequence[Finding]) -> str:
    ids = ", ".join(_finding_ids(findings))
    return (
        f"{status}: {len(findings)} finding(s) [{ids}]; no finding was "
        "discarded.")


@dataclasses.dataclass(frozen=True)
class ProjectField:
    """One canonical project field, merged from findings.

    ``fact_finding_ids`` and ``inference_finding_ids`` preserve an explicit
    FACT and a separately supplied INFERENCE independently.  The inference is
    never counted as corroboration.
    """

    field: str
    value: Any
    unit: str | None
    status: str
    statement: str
    evidence: tuple[EvidenceAddress, ...] = ()
    finding_ids: tuple[str, ...] = ()
    fact_finding_ids: tuple[str, ...] = ()
    inference_finding_ids: tuple[str, ...] = ()
    conflict_finding_ids: tuple[str, ...] = ()
    calculation: str | None = None
    inputs: tuple[Any, ...] = ()
    conflicts: tuple[str, ...] = ()
    missing: str | None = None
    revision: int = 0
    authority_class: str | None = None
    inference_corroborates_fact: bool = False

    def __post_init__(self) -> None:
        for name in (
                "evidence", "finding_ids", "fact_finding_ids",
                "inference_finding_ids", "conflict_finding_ids",
                "inputs", "conflicts"):
            object.__setattr__(self, name, tuple(getattr(self, name)))
        if not _text(self.field):
            raise InvestigationRefused("FIELD_NAME_MISSING", "field is required.")
        validate_status(self.status)
        if not isinstance(self.revision, int) or isinstance(self.revision, bool) \
                or self.revision < 0:
            raise InvestigationRefused(
                "FIELD_REVISION_INVALID",
                "revision must be a non-negative integer.")
        if any(not isinstance(item, EvidenceAddress) for item in self.evidence):
            raise InvestigationRefused(
                "FIELD_EVIDENCE_INVALID",
                "every field evidence item must be an EvidenceAddress.")
        _unique(self.evidence, name="evidence")
        _unique(self.finding_ids, name="finding_ids")
        _unique(self.fact_finding_ids, name="fact_finding_ids")
        _unique(self.inference_finding_ids, name="inference_finding_ids")
        _unique(self.conflict_finding_ids, name="conflict_finding_ids")
        if self.authority_class is not None and (
                self.authority_class not in AUTHORITY_CLASSES):
            raise InvestigationRefused(
                "FIELD_AUTHORITY_INVALID",
                f"unknown authority class {self.authority_class!r}.")
        if self.status == FACT:
            if self.value is None:
                raise InvestigationRefused(
                    "FACT_WITHOUT_VALUE", "a FACT field needs a value.")
            if not self.fact_finding_ids:
                raise InvestigationRefused(
                    "FACT_WITHOUT_FINDING",
                    "a FACT field needs its fact finding ids.")
            if not self.evidence:
                raise InvestigationRefused(
                    "FACT_WITHOUT_SOURCE",
                    "a FACT field needs an admitted evidence address.")
            if self.authority_class != AUTHORITY_SOURCE_SUPPORTED:
                raise InvestigationRefused(
                    "FACT_AUTHORITY_INVALID",
                    "a FACT field needs source-supported authority.")
            for address in self.evidence:
                address.admit()
        elif self.status == DERIVED:
            if self.value is None:
                raise InvestigationRefused(
                    "DERIVED_WITHOUT_VALUE", "a DERIVED field needs a value.")
            if not _text(self.calculation):
                raise InvestigationRefused(
                    "DERIVED_WITHOUT_CALCULATION",
                    "a DERIVED field needs its calculation.")
            if not self.inputs and not self.finding_ids:
                raise InvestigationRefused(
                    "DERIVED_WITHOUT_INPUTS",
                    "a DERIVED field needs traceable inputs.")
            if self.authority_class not in (
                    AUTHORITY_DERIVED, AUTHORITY_VERIFICATION):
                raise InvestigationRefused(
                    "DERIVED_AUTHORITY_INVALID",
                    "a DERIVED field needs derived/verification authority.")
            for address in self.evidence:
                address.admit()
        elif self.status == NOT_ESTABLISHED:
            if self.value is not None:
                raise InvestigationRefused(
                    "NOT_ESTABLISHED_WITH_VALUE",
                    "a NOT_ESTABLISHED field cannot carry a value.")
            if not _text(self.statement) and not _text(self.missing):
                raise InvestigationRefused(
                    "NOT_ESTABLISHED_WITHOUT_REASON",
                    "a NOT_ESTABLISHED field needs a reason.")
        elif self.status == CONFLICTED:
            if not self.conflict_finding_ids:
                raise InvestigationRefused(
                    "CONFLICTED_WITHOUT_FINDINGS",
                    "a CONFLICTED field needs its conflicting finding ids.")
            if not _text(self.statement) and not self.conflicts:
                raise InvestigationRefused(
                    "CONFLICTED_WITHOUT_REASON",
                    "a CONFLICTED field needs a reason.")
        elif self.status in (UNRESOLVED, INFERENCE):
            if not _text(self.statement):
                raise InvestigationRefused(
                    "FIELD_WITHOUT_REASON",
                    f"a {self.status} field needs a statement.")
        elif self.status == ENGINEERING_APPROVAL_REQUIRED:
            if not _text(self.statement):
                raise InvestigationRefused(
                    "FIELD_WITHOUT_REASON",
                    "an ENGINEERING_APPROVAL_REQUIRED field needs a statement.")

    @property
    def admitted(self) -> bool:
        return self.status in DECIDED_STATUSES and self.value is not None

    def as_mapping(self) -> dict[str, Any]:
        return {
            "field": self.field,
            "value": self.value,
            "unit": self.unit,
            "status": self.status,
            "admitted": self.admitted,
            "statement": self.statement,
            "evidence": [item.as_mapping() for item in self.evidence],
            "finding_ids": list(self.finding_ids),
            "fact_finding_ids": list(self.fact_finding_ids),
            "inference_finding_ids": list(self.inference_finding_ids),
            "conflict_finding_ids": list(self.conflict_finding_ids),
            "calculation": self.calculation,
            "inputs": list(self.inputs),
            "conflicts": list(self.conflicts),
            "missing": self.missing,
            "revision": self.revision,
            "authority_class": self.authority_class,
            "inference_corroborates_fact": self.inference_corroborates_fact,
        }


def merge_field_findings(
    entity_id: str,
    field: str,
    findings: Sequence[Finding],
) -> ProjectField:
    """Merge findings for one field.

    This mirrors the G1.5 ``combine_field_readings`` semantics: explicit FACT
    plus INFERENCE preserves both and never counts the inference as
    corroboration; multiple inferences never become FACT; disagreement becomes
    CONFLICTED with no winner.  It is implemented here because an
    ``EvidenceAddress`` may use a detail/annotation location without a page,
    while the G1.5 reading contract requires a page.
    """
    if not _text(entity_id) or not _text(field):
        raise InvestigationRefused(
            "MERGE_INPUT_INVALID", "entity_id and field are required.")
    ordered = _sorted_findings(findings)
    for item in ordered:
        if not isinstance(item, Finding):
            raise InvestigationRefused(
                "MERGE_FINDING_INVALID", "every finding must be a Finding.")
    unique: dict[str, Finding] = {}
    for item in ordered:
        previous = unique.get(item.finding_id)
        if previous is not None:
            if previous != item:
                raise InvestigationRefused(
                    "DUPLICATE_FINDING_ID",
                    "two different findings share one deterministic id.")
            continue
        unique[item.finding_id] = item
    ordered = tuple(unique[key] for key in sorted(unique))
    if any(item.entity_id != entity_id or item.field != field for item in ordered):
        raise InvestigationRefused(
            "MERGE_SCOPE_MISMATCH",
            "every finding must share the same entity and field.")
    project_ids = {item.project_id for item in ordered}
    if len(project_ids) > 1:
        raise InvestigationRefused(
            "MERGE_PROJECT_MISMATCH",
            "every finding must share the same project id.")
    active = tuple(item for item in ordered if item.superseded_by is None)
    if not active:
        return ProjectField(
            field=field, value=None, unit=None, status=NOT_ESTABLISHED,
            statement="No active finding exists for this field.",
            missing="no active finding", revision=0,
            authority_class=AUTHORITY_MISSING)
    evidence = _evidence(active)
    facts = tuple(item for item in active if item.status == FACT)
    derived = tuple(item for item in active if item.status == DERIVED)
    inferences = tuple(item for item in active if item.status == INFERENCE)
    conflicts = tuple(item for item in active if item.status == CONFLICTED)
    unresolved = tuple(item for item in active if item.status == UNRESOLVED)
    engineering = tuple(
        item for item in active
        if item.status == ENGINEERING_APPROVAL_REQUIRED)
    absences = tuple(item for item in active if item.status == NOT_ESTABLISHED)
    unit_conflict = _unit_conflict(active)

    def build(
        status: str, value: Any, decisive: Finding | None,
        *, conflict_ids: tuple[str, ...] = (),
        statements: tuple[str, ...] = (),
    ) -> ProjectField:
        return ProjectField(
            field=field, value=value,
            unit=decisive.unit if decisive is not None else None,
            status=status,
            statement=" ".join(dict.fromkeys(statements)) or (
                _status_summary(status, active)),
            evidence=evidence,
            finding_ids=_finding_ids(active),
            fact_finding_ids=_finding_ids(facts),
            inference_finding_ids=_finding_ids(inferences),
            conflict_finding_ids=tuple(sorted(set(conflict_ids))),
            calculation=(
                decisive.calculation if decisive is not None else None),
            inputs=(
                decisive.calculation_inputs if decisive is not None else ()),
            conflicts=tuple(
                dict.fromkeys(
                    statement
                    for item in active
                    for statement in item.conflicts
                )),
            missing=(
                decisive.missing if decisive is not None
                else (active[0].missing if active else None)),
            revision=max(item.project_revision for item in active),
            authority_class=_authority_for_status(status, decisive, active),
            inference_corroborates_fact=False)

    if unit_conflict:
        return build(
            CONFLICTED, None, None,
            conflict_ids=_finding_ids(active),
            statements=(
                "findings use different units; no value is selected.",))
    if conflicts or unresolved or engineering:
        status = (
            CONFLICTED if conflicts else
            ENGINEERING_APPROVAL_REQUIRED if engineering else UNRESOLVED)
        return build(
            status, None, None,
            conflict_ids=_finding_ids(conflicts + engineering + unresolved),
            statements=tuple(
                f"{item.finding_id}: {item.status} — {item.statement}"
                for item in conflicts + engineering + unresolved))
    if facts:
        fact_values = {_canonical_value(item.value) for item in facts}
        if len(fact_values) > 1:
            return build(
                CONFLICTED, None, None,
                conflict_ids=_finding_ids(facts),
                statements=(
                    "explicit FACT findings disagree; no winner is chosen.",))
        decisive = facts[0]
        for item in derived + inferences:
            if not _values_agree(decisive.value, item.value):
                return build(
                    CONFLICTED, None, None,
                    conflict_ids=_finding_ids((decisive, item)),
                    statements=(
                        f"{decisive.finding_id} and {item.finding_id} "
                        "disagree; no winner is chosen.",))
        return build(
            FACT, decisive.value, decisive,
            statements=(
                "The explicit FACT is preserved. Any INFERENCE is preserved "
                "separately and is not counted as corroboration.",))
    if derived:
        derived_values = {_canonical_value(item.value) for item in derived}
        if len(derived_values) > 1:
            return build(
                CONFLICTED, None, None,
                conflict_ids=_finding_ids(derived),
                statements=(
                    "DERIVED findings disagree; no winner is chosen.",))
        decisive = derived[0]
        for item in inferences:
            if not _values_agree(decisive.value, item.value):
                return build(
                    CONFLICTED, None, None,
                    conflict_ids=_finding_ids((decisive, item)),
                    statements=(
                        f"{decisive.finding_id} and {item.finding_id} "
                        "disagree; no winner is chosen.",))
        return build(
            DERIVED, decisive.value, decisive,
            statements=(
                "The DERIVED value is preserved. Any INFERENCE is preserved "
                "separately and is not counted as corroboration.",))
    if inferences:
        inference_values = {_canonical_value(item.value) for item in inferences}
        if len(inference_values) > 1:
            return build(
                CONFLICTED, None, None,
                conflict_ids=_finding_ids(inferences),
                statements=(
                    "INFERENCE findings disagree; no value is chosen.",))
        decisive = inferences[0]
        return build(
            INFERENCE, decisive.value, decisive,
            statements=(
                "All readings are INFERENCE. Agreement does not promote them "
                "to FACT or DERIVED.",))
    return build(
        NOT_ESTABLISHED, None, None,
        statements=tuple(
            item.statement or item.missing or "not established"
            for item in absences))


@dataclasses.dataclass(frozen=True)
class ProjectEntity:
    entity_id: str
    entity_type: str
    aliases: tuple[EntityAlias, ...] = ()
    fields: tuple[ProjectField, ...] = ()
    relationships: tuple[str, ...] = ()
    statement: str = ""

    def __post_init__(self) -> None:
        for name in ("aliases", "fields", "relationships"):
            object.__setattr__(self, name, tuple(getattr(self, name)))
        if not _text(self.entity_id):
            raise InvestigationRefused("ENTITY_ID_MISSING", "entity_id is required.")
        if self.entity_type not in ENTITY_TYPES:
            raise InvestigationRefused(
                "ENTITY_TYPE_INVALID",
                f"unknown entity type {self.entity_type!r}.")
        if any(not isinstance(item, EntityAlias) for item in self.aliases):
            raise InvestigationRefused(
                "ENTITY_ALIAS_INVALID", "every alias must be an EntityAlias.")
        for alias in self.aliases:
            if alias.entity_id != self.entity_id:
                raise InvestigationRefused(
                    "ENTITY_ALIAS_MISMATCH",
                    f"alias {alias.alias_id!r} belongs to another entity.")
        _unique(tuple(item.alias_id for item in self.aliases), name="alias ids")
        if any(not isinstance(item, ProjectField) for item in self.fields):
            raise InvestigationRefused(
                "ENTITY_FIELD_INVALID", "every field must be a ProjectField.")
        _unique(tuple(item.field for item in self.fields), name="field names")
        _unique(self.relationships, name="relationships")

    def field(self, name: str) -> ProjectField:
        for item in self.fields:
            if item.field == name:
                return item
        raise KeyError(name)

    def as_mapping(self) -> dict[str, Any]:
        return {
            "entity_id": self.entity_id,
            "entity_type": self.entity_type,
            "aliases": [item.as_mapping() for item in self.aliases],
            "fields": [item.as_mapping() for item in self.fields],
            "relationships": list(self.relationships),
            "statement": self.statement,
        }


@dataclasses.dataclass(frozen=True)
class EvidenceInventoryEntry:
    address: EvidenceAddress
    state: str
    examined_by: str | None = None
    finding_ids: tuple[str, ...] = ()
    note: str | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "finding_ids", tuple(self.finding_ids))
        if not isinstance(self.address, EvidenceAddress):
            raise InvestigationRefused(
                "INVENTORY_ADDRESS_INVALID",
                "address must be an EvidenceAddress.")
        if self.state not in EVIDENCE_INVENTORY_STATES:
            raise InvestigationRefused(
                "INVENTORY_STATE_INVALID",
                f"unknown inventory state {self.state!r}.")
        _unique(self.finding_ids, name="finding_ids")
        if self.state == EVIDENCE_EXAMINED and not _text(self.examined_by):
            raise InvestigationRefused(
                "INVENTORY_EXAMINER_REQUIRED",
                "an EXAMINED entry needs examined_by.")
        if self.state == EVIDENCE_UNEXAMINED and self.finding_ids:
            raise InvestigationRefused(
                "INVENTORY_UNEXAMINED_HAS_FINDINGS",
                "an UNEXAMINED entry cannot carry finding ids.")
        if self.state == EVIDENCE_NOT_PRESENT and not _text(self.note):
            raise InvestigationRefused(
                "INVENTORY_NOTE_REQUIRED",
                "a NOT_PRESENT entry needs a note.")

    def as_mapping(self) -> dict[str, Any]:
        return {
            "address": self.address.as_mapping(),
            "address_id": self.address.address_id,
            "state": self.state,
            "examined_by": self.examined_by,
            "finding_ids": list(self.finding_ids),
            "note": self.note,
        }


@dataclasses.dataclass(frozen=True)
class EvidenceInventory:
    entries: tuple[EvidenceInventoryEntry, ...] = ()

    def __post_init__(self) -> None:
        object.__setattr__(self, "entries", tuple(self.entries))
        if any(not isinstance(item, EvidenceInventoryEntry) for item in self.entries):
            raise InvestigationRefused(
                "INVENTORY_ENTRY_INVALID",
                "every inventory entry must be an EvidenceInventoryEntry.")
        _unique(
            tuple(item.address.address_id for item in self.entries),
            name="inventory addresses")

    @property
    def examined(self) -> tuple[EvidenceInventoryEntry, ...]:
        return tuple(
            item for item in self.entries if item.state == EVIDENCE_EXAMINED)

    @property
    def unexamined(self) -> tuple[EvidenceInventoryEntry, ...]:
        return tuple(
            item for item in self.entries if item.state == EVIDENCE_UNEXAMINED)

    @property
    def not_present(self) -> tuple[EvidenceInventoryEntry, ...]:
        return tuple(
            item for item in self.entries if item.state == EVIDENCE_NOT_PRESENT)

    @property
    def is_exhausted(self) -> bool:
        """True when there is at least one entry and none is UNEXAMINED.

        This is inventory exhaustion only.  The coordinator's
        ``EVIDENCE_EXHAUSTED`` outcome additionally requires no new evidence
        and no progress.
        """
        return bool(self.entries) and not self.unexamined

    def entry_for(self, address: EvidenceAddress) -> EvidenceInventoryEntry | None:
        for entry in self.entries:
            if entry.address.address_id == address.address_id:
                return entry
        return None

    def as_mapping(self) -> dict[str, Any]:
        return {
            "entries": [item.as_mapping() for item in self.entries],
            "examined_count": len(self.examined),
            "unexamined_count": len(self.unexamined),
            "not_present_count": len(self.not_present),
            "is_exhausted": self.is_exhausted,
        }


@dataclasses.dataclass(frozen=True)
class ProjectModel:
    project_id: str
    revision: int
    entities: tuple[ProjectEntity, ...] = ()
    evidence_inventory: EvidenceInventory = dataclasses.field(
        default_factory=EvidenceInventory)
    findings: tuple[Finding, ...] = ()
    events: tuple[InvestigationEvent, ...] = ()
    contradictions: tuple[Contradiction, ...] = ()
    escalations: tuple[Escalation, ...] = ()
    unresolved: tuple[str, ...] = ()
    schema: str = PROJECT_SCHEMA

    def __post_init__(self) -> None:
        for name in (
                "entities", "findings", "events", "contradictions",
                "escalations", "unresolved"):
            object.__setattr__(self, name, tuple(getattr(self, name)))
        if not _text(self.project_id):
            raise InvestigationRefused("PROJECT_ID_MISSING", "project_id is required.")
        if not isinstance(self.revision, int) or isinstance(self.revision, bool) \
                or self.revision < 0:
            raise InvestigationRefused(
                "MODEL_REVISION_INVALID",
                "revision must be a non-negative integer.")
        if any(not isinstance(item, ProjectEntity) for item in self.entities):
            raise InvestigationRefused(
                "MODEL_ENTITY_INVALID",
                "every entity must be a ProjectEntity.")
        _unique(tuple(item.entity_id for item in self.entities), name="entity ids")
        self._validate_aliases()
        if any(not isinstance(item, Finding) for item in self.findings):
            raise InvestigationRefused(
                "MODEL_FINDING_INVALID", "every finding must be a Finding.")
        _unique(tuple(item.finding_id for item in self.findings), name="finding ids")
        if any(not isinstance(item, InvestigationEvent) for item in self.events):
            raise InvestigationRefused(
                "MODEL_EVENT_INVALID", "every event must be an InvestigationEvent.")
        _unique(tuple(item.event_id for item in self.events), name="event ids")
        sequences = tuple(item.sequence for item in self.events)
        if sequences != tuple(range(len(sequences))):
            raise InvestigationRefused(
                "MODEL_EVENT_SEQUENCE_INVALID",
                "event history must be contiguous and ordered from sequence 0.")
        known_findings = {item.finding_id for item in self.findings}
        for item in self.findings:
            if item.superseded_by is not None and (
                    item.superseded_by not in known_findings):
                raise InvestigationRefused(
                    "MODEL_BROKEN_SUPERSESSION_REFERENCE",
                    f"finding {item.finding_id!r} names unknown superseding "
                    f"finding {item.superseded_by!r}.")
            for superseded_id in item.supersedes:
                if superseded_id not in known_findings:
                    raise InvestigationRefused(
                        "MODEL_BROKEN_SUPERSESSION_REFERENCE",
                        f"finding {item.finding_id!r} supersedes unknown "
                        f"{superseded_id!r}.")
        if any(not isinstance(item, Contradiction) for item in self.contradictions):
            raise InvestigationRefused(
                "MODEL_CONTRADICTION_INVALID",
                "every contradiction must be a Contradiction.")
        _unique(
            tuple(item.contradiction_id for item in self.contradictions),
            name="contradiction ids")
        if any(not isinstance(item, Escalation) for item in self.escalations):
            raise InvestigationRefused(
                "MODEL_ESCALATION_INVALID", "every escalation must be an Escalation.")
        _unique(
            tuple(item.escalation_id for item in self.escalations),
            name="escalation ids")
        for collection, name in (
                (self.findings, "finding"),
                (self.events, "event")):
            for item in collection:
                if item.project_id != self.project_id:
                    raise InvestigationRefused(
                        "MODEL_PROJECT_MISMATCH",
                        f"{name} {getattr(item, name + '_id', '?')!r} belongs to "
                        "another project.")
                if item.project_revision > self.revision:
                    raise InvestigationRefused(
                        "MODEL_FUTURE_REVISION",
                        f"{name} revision {item.project_revision} is ahead of the "
                        f"model revision {self.revision}.")
        for item in self.contradictions + self.escalations:
            if item.project_id != self.project_id:
                raise InvestigationRefused(
                    "MODEL_PROJECT_MISMATCH",
                    "a contradiction/escalation belongs to another project.")
        for entity in self.entities:
            for field in entity.fields:
                for finding_id in field.finding_ids:
                    if finding_id not in known_findings:
                        raise InvestigationRefused(
                            "MODEL_BROKEN_FINDING_REFERENCE",
                            f"field {entity.entity_id}.{field.field} names unknown "
                            f"finding {finding_id!r}.")
        for item in self.contradictions:
            for finding_id in item.finding_ids:
                if finding_id not in known_findings:
                    raise InvestigationRefused(
                        "MODEL_BROKEN_FINDING_REFERENCE",
                        f"contradiction names unknown finding {finding_id!r}.")
        known_contradictions = {
            item.contradiction_id for item in self.contradictions}
        for escalation in self.escalations:
            for contradiction_id in escalation.contradiction_ids:
                if contradiction_id not in known_contradictions:
                    raise InvestigationRefused(
                        "MODEL_BROKEN_CONTRADICTION_REFERENCE",
                        f"escalation names unknown contradiction "
                        f"{contradiction_id!r}.")
        _unique(self.unresolved, name="unresolved fields")

    def _validate_aliases(self) -> None:
        merge_map: dict[tuple[str, str], str] = {}
        for entity in self.entities:
            for alias in entity.aliases:
                if alias.alias_type in AUTO_MERGE_FORBIDDEN_ALIAS_TYPES:
                    # Observation aliases are retained but never constrain
                    # canonical identity.
                    continue
                if not alias.merge_authorised:
                    continue
                key = (alias.alias_type, alias.normalized_value)
                existing = merge_map.get(key)
                if existing is not None and existing != entity.entity_id:
                    raise InvestigationRefused(
                        "ALIAS_CONFLICT",
                        f"merge-authorised alias {alias.alias_type!r} "
                        f"{alias.normalized_value!r} names two entities "
                        f"({existing!r}, {entity.entity_id!r}).")
                merge_map[key] = entity.entity_id

    def entity(self, entity_id: str) -> ProjectEntity:
        for item in self.entities:
            if item.entity_id == entity_id:
                return item
        raise KeyError(entity_id)

    def field(self, entity_id: str, field: str) -> ProjectField:
        return self.entity(entity_id).field(field)

    def outcome_for(self, entity_id: str, field: str) -> str | None:
        for event in reversed(self.events):
            if event.kind not in OUTCOME_EVENT_KINDS:
                continue
            payload = event.payload
            if payload.get("entity_id") == entity_id and \
                    payload.get("field") == field:
                outcome = payload.get("outcome")
                if outcome in INVESTIGATION_OUTCOMES:
                    return outcome
        return None

    def model_digest(self) -> str:
        outcomes = []
        for event in self.events:
            if event.kind not in OUTCOME_EVENT_KINDS:
                continue
            payload = event.payload
            if payload.get("entity_id") and payload.get("field"):
                outcomes.append({
                    "entity_id": payload.get("entity_id"),
                    "field": payload.get("field"),
                    "outcome": payload.get("outcome"),
                })
        return _digest({
            "schema": self.schema,
            "project_id": self.project_id,
            "revision": self.revision,
            "entities": [item.as_mapping() for item in self.entities],
            "evidence_inventory": self.evidence_inventory.as_mapping(),
            "contradictions": [
                item.as_mapping() for item in self.contradictions],
            "escalations": [item.as_mapping() for item in self.escalations],
            "unresolved": list(self.unresolved),
            "outcomes": sorted(
                outcomes,
                key=lambda item: (
                    item["entity_id"], item["field"], item["outcome"])),
        })

    def history_digest(self) -> str:
        return _digest({
            "schema": self.schema,
            "project_id": self.project_id,
            "findings": [
                item.as_mapping() for item in sorted(
                    self.findings, key=lambda item: item.finding_id)],
            "events": [
                item.as_mapping() for item in sorted(
                    self.events, key=lambda item: (item.sequence, item.event_id))],
        })

    def apply_finding(self, finding: Finding) -> "ProjectModel":
        if not isinstance(finding, Finding):
            raise InvestigationRefused(
                "FINDING_INVALID", "apply_finding expects a Finding.")
        if finding.project_id != self.project_id:
            raise InvestigationRefused(
                "PROJECT_MISMATCH", "the finding belongs to another project.")
        if finding.finding_id in {item.finding_id for item in self.findings}:
            return self
        if finding.project_revision != self.revision:
            raise InvestigationRefused(
                "STALE_FINDING",
                f"finding revision {finding.project_revision} is not the current "
                f"model revision {self.revision}.")
        if finding.superseded_by is not None:
            raise InvestigationRefused(
                "SUPERSEDED_FINDING",
                "a finding cannot arrive already superseded.")
        try:
            entity = self.entity(finding.entity_id)
        except KeyError as exc:
            raise InvestigationRefused(
                "UNKNOWN_ENTITY",
                f"finding names unknown entity {finding.entity_id!r}.") from exc
        known = {item.finding_id: item for item in self.findings}
        for superseded_id in finding.supersedes:
            old = known.get(superseded_id)
            if old is None:
                raise InvestigationRefused(
                    "UNKNOWN_SUPERSEDED_FINDING",
                    f"finding {finding.finding_id!r} supersedes unknown "
                    f"{superseded_id!r}.")
            if old.entity_id != finding.entity_id or old.field != finding.field:
                raise InvestigationRefused(
                    "SUPERSESSION_SCOPE_MISMATCH",
                    "a finding may supersede only a finding of the same "
                    "entity and field.")
            if old.superseded_by is not None:
                raise InvestigationRefused(
                    "ALREADY_SUPERSEDED",
                    f"finding {superseded_id!r} is already superseded.")
        history: list[Finding] = []
        for item in self.findings:
            if item.finding_id in finding.supersedes:
                history.append(dataclasses.replace(
                    item, superseded_by=finding.finding_id))
            else:
                history.append(item)
        history.append(finding)
        active = tuple(
            item for item in history
            if item.entity_id == finding.entity_id
            and item.field == finding.field
            and item.superseded_by is None)
        merged = merge_field_findings(
            finding.entity_id, finding.field, active)
        fields = tuple(
            merged if item.field == merged.field else item
            for item in entity.fields)
        if not any(item.field == merged.field for item in entity.fields):
            fields = tuple(sorted(
                entity.fields + (merged,), key=lambda item: item.field))
        updated_entity = dataclasses.replace(entity, fields=fields)
        entities = tuple(
            updated_entity if item.entity_id == entity.entity_id else item
            for item in self.entities)
        contradictions = tuple(
            item for item in self.contradictions
            if not (item.entity_id == finding.entity_id
                    and item.field == finding.field))
        new_contradiction_id: str | None = None
        if merged.status in (CONFLICTED, ENGINEERING_APPROVAL_REQUIRED):
            conflict_ids = tuple(dict.fromkeys(
                merged.conflict_finding_ids
                or merged.fact_finding_ids
                or merged.inference_finding_ids
                or merged.finding_ids))
            if len(conflict_ids) >= 2:
                contradiction = Contradiction(
                    project_id=self.project_id,
                    entity_id=finding.entity_id,
                    field=finding.field,
                    finding_ids=conflict_ids,
                    status=merged.status,
                    required_authority=(
                        AUTHORITY_ENGINEER_CONFIRMATION
                        if merged.status == CONFLICTED
                        else AUTHORITY_ENGINEER_APPROVAL),
                    statement=merged.statement,
                    project_revision=self.revision + 1)
                new_contradiction_id = contradiction.contradiction_id
                contradictions = contradictions + (contradiction,)
        unresolved = set(self.unresolved)
        key = f"{finding.entity_id}.{finding.field}"
        if merged.status in DECIDED_STATUSES:
            unresolved.discard(key)
        else:
            unresolved.add(key)
        new_revision = self.revision + 1
        event = InvestigationEvent(
            project_id=self.project_id,
            project_revision=new_revision,
            sequence=len(self.events),
            kind=EVENT_FINDING,
            actor=finding.engine_id,
            causation_ids=tuple(
                dict.fromkeys(
                    (finding.request_id,)
                    + tuple(finding.input_finding_ids))),
            payload={
                "finding_id": finding.finding_id,
                "entity_id": finding.entity_id,
                "field": finding.field,
                "status": merged.status,
                "value": merged.value,
                "revision": new_revision,
                "contradiction_id": new_contradiction_id,
            })
        return dataclasses.replace(
            self,
            revision=new_revision,
            entities=entities,
            findings=tuple(history),
            events=self.events + (event,),
            contradictions=tuple(sorted(
                contradictions,
                key=lambda item: item.contradiction_id)),
            unresolved=tuple(sorted(unresolved)))

    def apply_event(
        self,
        event: InvestigationEvent,
        *,
        contradiction: Contradiction | None = None,
        escalation: Escalation | None = None,
    ) -> "ProjectModel":
        if not isinstance(event, InvestigationEvent):
            raise InvestigationRefused(
                "EVENT_INVALID", "apply_event expects an InvestigationEvent.")
        if event.project_id != self.project_id:
            raise InvestigationRefused(
                "PROJECT_MISMATCH", "the event belongs to another project.")
        if event.event_id in {item.event_id for item in self.events}:
            return self
        if event.project_revision != self.revision:
            raise InvestigationRefused(
                "STALE_EVENT",
                f"event revision {event.project_revision} is not the current "
                f"model revision {self.revision}.")
        if event.sequence != len(self.events):
            raise InvestigationRefused(
                "EVENT_SEQUENCE_INVALID",
                f"event sequence {event.sequence} is not the next sequence "
                f"{len(self.events)}.")
        if event.kind == EVENT_FINDING:
            raise InvestigationRefused(
                "USE_APPLY_FINDING",
                "a FINDING event is recorded by apply_finding().")
        contradictions = self.contradictions
        if contradiction is not None:
            if not isinstance(contradiction, Contradiction):
                raise InvestigationRefused(
                    "CONTRADICTION_INVALID",
                    "contradiction must be a Contradiction.")
            if contradiction.project_id != self.project_id:
                raise InvestigationRefused(
                    "PROJECT_MISMATCH",
                    "the contradiction belongs to another project.")
            if contradiction.project_revision != self.revision:
                raise InvestigationRefused(
                    "STALE_CONTRADICTION",
                    "the contradiction revision is not the current model "
                    "revision.")
            contradictions = tuple(
                item for item in contradictions
                if not (item.entity_id == contradiction.entity_id
                        and item.field == contradiction.field))
            contradictions = tuple(sorted(
                contradictions + (contradiction,),
                key=lambda item: item.contradiction_id))
        escalations = self.escalations
        if escalation is not None:
            if not isinstance(escalation, Escalation):
                raise InvestigationRefused(
                    "ESCALATION_INVALID",
                    "escalation must be an Escalation.")
            if escalation.project_id != self.project_id:
                raise InvestigationRefused(
                    "PROJECT_MISMATCH",
                    "the escalation belongs to another project.")
            if escalation.project_revision != self.revision:
                raise InvestigationRefused(
                    "STALE_ESCALATION",
                    "the escalation revision is not the current model revision.")
            escalations = tuple(
                item for item in escalations
                if item.escalation_id != escalation.escalation_id)
            escalations = tuple(sorted(
                escalations + (escalation,),
                key=lambda item: item.escalation_id))
        return dataclasses.replace(
            self,
            revision=self.revision + 1,
            events=self.events + (event,),
            contradictions=contradictions,
            escalations=escalations)

    def as_mapping(self) -> dict[str, Any]:
        return {
            "schema": self.schema,
            "project_id": self.project_id,
            "revision": self.revision,
            "entities": [item.as_mapping() for item in self.entities],
            "evidence_inventory": self.evidence_inventory.as_mapping(),
            "findings": [
                item.as_mapping() for item in sorted(
                    self.findings, key=lambda item: item.finding_id)],
            "events": [
                item.as_mapping() for item in sorted(
                    self.events, key=lambda item: (item.sequence, item.event_id))],
            "contradictions": [
                item.as_mapping() for item in sorted(
                    self.contradictions,
                    key=lambda item: item.contradiction_id)],
            "escalations": [
                item.as_mapping() for item in sorted(
                    self.escalations, key=lambda item: item.escalation_id)],
            "unresolved": list(self.unresolved),
            "model_digest": self.model_digest(),
            "history_digest": self.history_digest(),
        }


def apply_finding(model: ProjectModel, finding: Finding) -> ProjectModel:
    """Module-level convenience wrapper for ``ProjectModel.apply_finding``."""
    if not isinstance(model, ProjectModel):
        raise InvestigationRefused(
            "MODEL_INVALID", "model must be a ProjectModel.")
    return model.apply_finding(finding)


def apply_event(
    model: ProjectModel,
    event: InvestigationEvent,
    *,
    contradiction: Contradiction | None = None,
    escalation: Escalation | None = None,
) -> ProjectModel:
    """Module-level convenience wrapper for ``ProjectModel.apply_event``."""
    if not isinstance(model, ProjectModel):
        raise InvestigationRefused(
            "MODEL_INVALID", "model must be a ProjectModel.")
    return model.apply_event(
        event, contradiction=contradiction, escalation=escalation)


def model_digest(model: ProjectModel) -> str:
    if not isinstance(model, ProjectModel):
        raise InvestigationRefused(
            "MODEL_INVALID", "model must be a ProjectModel.")
    return model.model_digest()


def history_digest(model: ProjectModel) -> str:
    if not isinstance(model, ProjectModel):
        raise InvestigationRefused(
            "MODEL_INVALID", "model must be a ProjectModel.")
    return model.history_digest()
