"""G1.6.3 — atomic investigation-round transaction.

The G1.6.1 project model applies one finding and one event per revision.  A
coordinator round can collect findings from several engines at one revision;
applying them one by one through ``apply_finding`` would make every finding
after the first stale by construction.  This module is the additive transaction
layer that applies a complete round — findings, events and an evidence-inventory
replacement — as exactly one new immutable model revision.

It reuses the existing public ``merge_field_findings`` semantics.  It does not
modify ``project_structural_model.py`` and does not add a batch API to the model.

Hard rules:

  * the complete incoming batch is validated before anything is built;
  * a finding must carry the current revision, a request id and an engine
    authority that an engine is allowed to emit;
  * input-finding references must resolve, supersession must target an active
    same-entity/same-field finding, and same-batch supersession is refused;
  * findings are grouped deterministically by entity and field;
  * FACT and INFERENCE remain separate, multiple inferences never become FACT,
    and disagreement is CONFLICTED with no winner;
  * contradictions and unresolved fields are updated exactly as the existing
    single-finding model does;
  * the new model is built only after every check passes, so a failure leaves
    the input model untouched and returns no partial result.
"""
from __future__ import annotations

import dataclasses
from collections.abc import Mapping, Sequence
from types import MappingProxyType
from typing import Any

from app.cad_engine.evidence_promotion import (
    AUTHORITY_CONFLICTED,
    AUTHORITY_ENGINEER_APPROVAL,
    AUTHORITY_ENGINEER_CONFIRMATION,
    AUTHORITY_MISSING,
    AUTHORITY_REFERRAL,
)
from app.cad_engine.field_evidence_status import (
    CONFLICTED,
    DECIDED_STATUSES,
    ENGINEERING_APPROVAL_REQUIRED,
    NOT_ESTABLISHED,
)
from app.cad_engine.investigation_contracts import (
    EVENT_BUDGET_EXHAUSTED,
    EVENT_EVIDENCE_EXHAUSTED,
    EVENT_FINDING,
    EVENT_KINDS,
    EVENT_OUTCOME,
    EVENT_RESOLVED,
    FIELD_STATUSES,
    INVESTIGATION_OUTCOMES,
    Contradiction,
    EvidenceAddress,
    Finding,
    InvestigationEvent,
    InvestigationRefused,
    canonical_json,
)
from app.cad_engine.investigation_invocation import (
    ENGINE_FINDING_AUTHORITIES,
)
from app.cad_engine.project_structural_model import (
    EvidenceInventory,
    EvidenceInventoryEntry,
    ProjectEntity,
    ProjectField,
    ProjectModel,
    merge_field_findings,
)

__all__ = [
    "RoundEvent",
    "RoundResult",
    "apply_investigation_round",
]

_EXPECTED_OUTCOME_BY_EVENT = {
    EVENT_EVIDENCE_EXHAUSTED: "EVIDENCE_EXHAUSTED",
    EVENT_BUDGET_EXHAUSTED: "BUDGET_EXHAUSTED",
    EVENT_RESOLVED: "RESOLVED",
}


def _text(value: Any) -> str | None:
    return value if isinstance(value, str) and value.strip() else None


def _plain(value: Any) -> Any:
    if isinstance(value, Mapping):
        return {
            str(key): _plain(item)
            for key, item in sorted(value.items(), key=lambda pair: str(pair[0]))}
    if isinstance(value, (list, tuple)):
        return [_plain(item) for item in value]
    return value


def _freeze(value: Any) -> Any:
    if isinstance(value, Mapping):
        return MappingProxyType({
            str(key): _freeze(item) for key, item in value.items()})
    if isinstance(value, (list, tuple)):
        return tuple(_freeze(item) for item in value)
    return value


def _material_signature(field: ProjectField | None) -> tuple[str, str, str | None]:
    if field is None:
        return ("ABSENT", "", None)
    return (field.status, canonical_json(field.value), field.unit)


def _contradiction_signature(
    contradictions: Sequence[Contradiction],
    entity_id: str,
    field: str,
) -> tuple[tuple[str, str], ...]:
    return tuple(sorted(
        (item.contradiction_id, item.status)
        for item in contradictions
        if item.entity_id == entity_id and item.field == field))


@dataclasses.dataclass(frozen=True)
class RoundEvent:
    """A coordinator event to append at the round's new revision.

    Finding events are created by the transaction itself; a caller may not
    submit one.  The payload is deep-frozen for immutability and converted back
    to plain data when the immutable ``InvestigationEvent`` is built.
    """

    kind: str
    actor: str
    payload: Mapping[str, Any] = dataclasses.field(default_factory=dict)
    causation_ids: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if self.kind not in EVENT_KINDS:
            raise InvestigationRefused(
                "ROUND_EVENT_KIND_INVALID",
                f"unknown event kind {self.kind!r}.")
        if self.kind == EVENT_FINDING:
            raise InvestigationRefused(
                "USE_TRANSACTION_FINDING_EVENT",
                "a FINDING event is created by the round transaction.")
        if not _text(self.actor):
            raise InvestigationRefused(
                "ROUND_EVENT_ACTOR_MISSING", "an event needs an actor.")
        if not isinstance(self.payload, Mapping):
            raise InvestigationRefused(
                "ROUND_EVENT_PAYLOAD_INVALID", "payload must be a mapping.")
        object.__setattr__(
            self, "causation_ids", tuple(self.causation_ids))
        for value in self.causation_ids:
            if not _text(value):
                raise InvestigationRefused(
                    "ROUND_EVENT_CAUSATION_INVALID",
                    "causation ids must be non-empty strings.")
        payload = _freeze(self.payload)
        if self.kind == EVENT_OUTCOME:
            outcome = payload.get("outcome")
            if outcome not in INVESTIGATION_OUTCOMES:
                raise InvestigationRefused(
                    "ROUND_EVENT_OUTCOME_INVALID",
                    f"unknown investigation outcome {outcome!r}.")
        elif self.kind in _EXPECTED_OUTCOME_BY_EVENT:
            expected = _EXPECTED_OUTCOME_BY_EVENT[self.kind]
            outcome = payload.get("outcome")
            if outcome is not None and outcome != expected:
                raise InvestigationRefused(
                    "ROUND_EVENT_OUTCOME_INVALID",
                    f"{self.kind} must carry outcome {expected!r}, not "
                    f"{outcome!r}.")
        object.__setattr__(self, "payload", payload)

    def as_mapping(self) -> dict[str, Any]:
        return {
            "kind": self.kind,
            "actor": self.actor,
            "payload": _plain(self.payload),
            "causation_ids": list(self.causation_ids),
        }


@dataclasses.dataclass(frozen=True)
class RoundResult:
    """The immutable result of one atomic round transaction."""

    model: ProjectModel
    applied_finding_ids: tuple[str, ...] = ()
    superseded_finding_ids: tuple[str, ...] = ()
    new_contradiction_ids: tuple[str, ...] = ()
    changed_fields: tuple[tuple[str, str], ...] = ()
    new_events: tuple[InvestigationEvent, ...] = ()
    revision_advanced: bool = False

    def __post_init__(self) -> None:
        for name in (
                "applied_finding_ids", "superseded_finding_ids",
                "new_contradiction_ids", "changed_fields", "new_events"):
            object.__setattr__(self, name, tuple(getattr(self, name)))
        if not isinstance(self.model, ProjectModel):
            raise InvestigationRefused(
                "TRANSACTION_MODEL_INVALID", "model must be a ProjectModel.")

    def as_mapping(self) -> dict[str, Any]:
        return {
            "model_revision": self.model.revision,
            "model_digest": self.model.model_digest(),
            "history_digest": self.model.history_digest(),
            "revision_advanced": self.revision_advanced,
            "applied_finding_ids": list(self.applied_finding_ids),
            "superseded_finding_ids": list(self.superseded_finding_ids),
            "new_contradiction_ids": list(self.new_contradiction_ids),
            "changed_fields": [list(item) for item in self.changed_fields],
            "new_event_ids": [item.event_id for item in self.new_events],
        }


def _validate_evidence_membership(
    inventory: EvidenceInventory,
    address: EvidenceAddress,
) -> None:
    if not inventory.entries:
        return
    entry = inventory.entry_for(address)
    if entry is None:
        raise InvestigationRefused(
            "EVIDENCE_NOT_IN_INVENTORY",
            f"evidence address {address.address_id!r} is not in the current "
            "evidence inventory.")
    if entry.state == "NOT_PRESENT":
        raise InvestigationRefused(
            "EVIDENCE_STATE_CONFLICT",
            f"evidence address {address.address_id!r} is declared NOT_PRESENT; "
            "a finding may not cite it.")


def _normalise_findings(
    model: ProjectModel,
    findings: Sequence[Finding],
    inventory: EvidenceInventory,
) -> dict[str, Finding]:
    unique: dict[str, Finding] = {}
    for finding in findings:
        if not isinstance(finding, Finding):
            raise InvestigationRefused(
                "TRANSACTION_FINDING_INVALID",
                "every transaction finding must be a Finding.")
        if finding.project_id != model.project_id:
            raise InvestigationRefused(
                "PROJECT_MISMATCH",
                "the finding belongs to another project.")
        if finding.project_revision != model.revision:
            raise InvestigationRefused(
                "STALE_FINDING",
                f"finding revision {finding.project_revision} is not the current "
                f"model revision {model.revision}.")
        if finding.superseded_by is not None:
            raise InvestigationRefused(
                "SUPERSEDED_FINDING",
                "a finding cannot arrive already superseded.")
        if not _text(finding.request_id):
            raise InvestigationRefused(
                "FINDING_REQUEST_MISSING",
                "a transaction finding needs its request id.")
        if finding.status not in FIELD_STATUSES:
            raise InvestigationRefused(
                "FINDING_STATUS_INVALID",
                f"unknown finding status {finding.status!r}.")
        if finding.authority_class not in ENGINE_FINDING_AUTHORITIES:
            raise InvestigationRefused(
                "FINDING_AUTHORITY_FORBIDDEN",
                f"engine finding authority {finding.authority_class!r} is not "
                "an engine-emittable authority class.")
        try:
            model.entity(finding.entity_id)
        except KeyError as exc:
            raise InvestigationRefused(
                "UNKNOWN_ENTITY",
                f"finding names unknown entity {finding.entity_id!r}.") from exc
        for address in finding.evidence:
            if not isinstance(address, EvidenceAddress):
                raise InvestigationRefused(
                    "FINDING_EVIDENCE_INVALID",
                    "every finding evidence item must be an EvidenceAddress.")
            address.admit()
            _validate_evidence_membership(inventory, address)

        previous = unique.get(finding.finding_id)
        if previous is not None:
            if previous != finding:
                raise InvestigationRefused(
                    "DUPLICATE_FINDING_ID",
                    "two different findings share one deterministic id.")
            continue
        unique[finding.finding_id] = finding

    batch_ids = set(unique)
    known_ids = {item.finding_id for item in model.findings} | batch_ids
    for finding in unique.values():
        for input_id in finding.input_finding_ids:
            if input_id not in known_ids:
                raise InvestigationRefused(
                    "UNKNOWN_INPUT_FINDING",
                    f"finding {finding.finding_id!r} names unknown input "
                    f"finding {input_id!r}.")
        for superseded_id in finding.supersedes:
            if superseded_id in batch_ids:
                raise InvestigationRefused(
                    "SAME_BATCH_SUPERSESSION",
                    "one finding in a batch may not supersede another finding "
                    "in the same batch.")
            old = next(
                (item for item in model.findings
                 if item.finding_id == superseded_id),
                None)
            if old is None:
                raise InvestigationRefused(
                    "UNKNOWN_SUPERSEDED_FINDING",
                    f"finding {finding.finding_id!r} supersedes unknown "
                    f"{superseded_id!r}.")
            if old.entity_id != finding.entity_id or old.field != finding.field:
                raise InvestigationRefused(
                    "SUPERSESSION_SCOPE_MISMATCH",
                    "a finding may supersede only a finding of the same entity "
                    "and field.")
            if (old.engine_id != finding.engine_id
                    or old.engine_version != finding.engine_version):
                raise InvestigationRefused(
                    "CROSS_ENGINE_SUPERSESSION_FORBIDDEN",
                    "a finding may supersede only an earlier finding from the "
                    "same engine; a different engine's disagreement remains a "
                    "conflict.")
            if old.superseded_by is not None:
                raise InvestigationRefused(
                    "ALREADY_SUPERSEDED",
                    f"finding {superseded_id!r} is already superseded.")

    targets: dict[str, str] = {}
    for finding in unique.values():
        for superseded_id in finding.supersedes:
            previous = targets.get(superseded_id)
            if previous is not None and previous != finding.finding_id:
                raise InvestigationRefused(
                    "DUPLICATE_SUPERSESSION_TARGET",
                    f"finding {superseded_id!r} is superseded by two findings "
                    "in one batch.")
            targets[superseded_id] = finding.finding_id
    _validate_input_graph(model.findings, unique)
    return unique


def _validate_input_graph(
    model_findings: Sequence[Finding],
    batch: Mapping[str, Finding],
) -> None:
    """Refuse a cycle in finding ``input_finding_ids`` provenance."""
    adjacency: dict[str, set[str]] = {}
    for finding in tuple(model_findings) + tuple(batch.values()):
        adjacency.setdefault(finding.finding_id, set()).update(
            finding.input_finding_ids)
    visiting: set[str] = set()
    visited: set[str] = set()

    def visit(node: str) -> None:
        if node in visited:
            return
        if node in visiting:
            raise InvestigationRefused(
                "INPUT_DEPENDENCY_CYCLE",
                f"finding input cycle at {node!r}.")
        visiting.add(node)
        for dependency in sorted(adjacency.get(node, ())):
            if dependency in adjacency:
                visit(dependency)
        visiting.remove(node)
        visited.add(node)

    for node in sorted(adjacency):
        visit(node)


def _normalise_events(events: Sequence[RoundEvent]) -> tuple[RoundEvent, ...]:
    ordered: list[RoundEvent] = []
    for event in events:
        if not isinstance(event, RoundEvent):
            raise InvestigationRefused(
                "ROUND_EVENT_INVALID",
                "every round event must be a RoundEvent.")
        ordered.append(event)
    return tuple(ordered)


def apply_investigation_round(
    model: ProjectModel,
    *,
    findings: Sequence[Finding] = (),
    events: Sequence[RoundEvent] = (),
    evidence_inventory: EvidenceInventory | None = None,
) -> RoundResult:
    """Apply one complete round at exactly one new model revision."""
    if not isinstance(model, ProjectModel):
        raise InvestigationRefused(
            "MODEL_INVALID", "model must be a ProjectModel.")
    if evidence_inventory is not None and not isinstance(
            evidence_inventory, EvidenceInventory):
        raise InvestigationRefused(
            "INVENTORY_INVALID",
            "evidence_inventory must be an EvidenceInventory or None.")

    incoming = tuple(findings)
    round_events = _normalise_events(tuple(events))
    effective_inventory = (
        evidence_inventory if evidence_inventory is not None
        else model.evidence_inventory)
    unique = _normalise_findings(model, incoming, effective_inventory)

    inventory_changed = (
        evidence_inventory is not None
        and evidence_inventory.entries != model.evidence_inventory.entries)
    existing_ids = {item.finding_id for item in model.findings}
    new_findings = [
        item for item in unique.values() if item.finding_id not in existing_ids]
    new_findings.sort(key=lambda item: item.finding_id)
    if not new_findings and not round_events and not inventory_changed:
        return RoundResult(model=model, revision_advanced=False)

    superseded_by: dict[str, str] = {}
    for finding in new_findings:
        for superseded_id in finding.supersedes:
            superseded_by[superseded_id] = finding.finding_id

    history: list[Finding] = [
        dataclasses.replace(item, superseded_by=superseded_by[item.finding_id])
        if item.finding_id in superseded_by else item
        for item in model.findings]
    history.extend(new_findings)

    new_revision = model.revision + 1
    entities: list[ProjectEntity] = list(model.entities)
    contradictions: list[Contradiction] = list(model.contradictions)
    unresolved: set[str] = set(model.unresolved)
    changed_fields: set[tuple[str, str]] = set()

    groups: dict[tuple[str, str], list[Finding]] = {}
    for finding in new_findings:
        groups.setdefault((finding.entity_id, finding.field), []).append(finding)

    merged_by_field: dict[tuple[str, str], ProjectField] = {}
    contradiction_by_field: dict[tuple[str, str], str] = {}
    new_contradictions: list[Contradiction] = []

    for entity_id, field_name in sorted(groups):
        entity = next(
            item for item in entities if item.entity_id == entity_id)
        old_field = next(
            (item for item in entity.fields if item.field == field_name), None)
        active = [
            item for item in history
            if item.entity_id == entity_id
            and item.field == field_name
            and item.superseded_by is None]
        merged = merge_field_findings(entity_id, field_name, active)
        merged_by_field[(entity_id, field_name)] = merged

        old_contradictions = _contradiction_signature(
            contradictions, entity_id, field_name)
        contradictions = [
            item for item in contradictions
            if not (item.entity_id == entity_id
                    and item.field == field_name)]
        new_contradiction: Contradiction | None = None
        if merged.status in (CONFLICTED, ENGINEERING_APPROVAL_REQUIRED):
            conflict_ids = tuple(dict.fromkeys(
                merged.conflict_finding_ids
                or merged.fact_finding_ids
                or merged.inference_finding_ids
                or merged.finding_ids))
            if len(conflict_ids) >= 2:
                new_contradiction = Contradiction(
                    project_id=model.project_id,
                    entity_id=entity_id,
                    field=field_name,
                    finding_ids=conflict_ids,
                    status=merged.status,
                    required_authority=(
                        AUTHORITY_ENGINEER_CONFIRMATION
                        if merged.status == CONFLICTED
                        else AUTHORITY_ENGINEER_APPROVAL),
                    statement=merged.statement,
                    project_revision=new_revision)
                contradictions.append(new_contradiction)
                contradiction_by_field[(entity_id, field_name)] = (
                    new_contradiction.contradiction_id)
                new_contradictions.append(new_contradiction)
        new_contradictions_for_field = _contradiction_signature(
            contradictions, entity_id, field_name)
        if (_material_signature(old_field) != _material_signature(merged)
                or old_contradictions != new_contradictions_for_field):
            changed_fields.add((entity_id, field_name))

        fields = tuple(
            merged if item.field == field_name else item
            for item in entity.fields)
        if not any(item.field == field_name for item in entity.fields):
            fields = tuple(sorted(
                entity.fields + (merged,), key=lambda item: item.field))
        updated = dataclasses.replace(entity, fields=fields)
        entities = [
            updated if item.entity_id == entity_id else item
            for item in entities]

        key = f"{entity_id}.{field_name}"
        if merged.status in DECIDED_STATUSES:
            unresolved.discard(key)
        else:
            unresolved.add(key)

    finding_events: list[InvestigationEvent] = []
    for finding in new_findings:
        key = (finding.entity_id, finding.field)
        merged = merged_by_field[key]
        finding_events.append(InvestigationEvent(
            project_id=model.project_id,
            project_revision=new_revision,
            sequence=len(model.events) + len(finding_events),
            kind=EVENT_FINDING,
            actor=finding.engine_id,
            causation_ids=tuple(dict.fromkeys(
                (finding.request_id,) + tuple(finding.input_finding_ids))),
            payload={
                "finding_id": finding.finding_id,
                "entity_id": finding.entity_id,
                "field": finding.field,
                "status": merged.status,
                "value": merged.value,
                "revision": new_revision,
                "contradiction_id": contradiction_by_field.get(key),
            }))

    event_records: list[InvestigationEvent] = []
    for event in round_events:
        event_records.append(InvestigationEvent(
            project_id=model.project_id,
            project_revision=new_revision,
            sequence=len(model.events) + len(finding_events) + len(event_records),
            kind=event.kind,
            actor=event.actor,
            causation_ids=event.causation_ids,
            payload=_plain(event.payload)))

    new_events = tuple(finding_events + event_records)
    new_model = ProjectModel(
        project_id=model.project_id,
        revision=new_revision,
        entities=tuple(entities),
        evidence_inventory=effective_inventory,
        findings=tuple(history),
        events=tuple(model.events) + new_events,
        contradictions=tuple(sorted(
            contradictions, key=lambda item: item.contradiction_id)),
        escalations=model.escalations,
        unresolved=tuple(sorted(unresolved)))

    return RoundResult(
        model=new_model,
        applied_finding_ids=tuple(
            sorted(item.finding_id for item in new_findings)),
        superseded_finding_ids=tuple(sorted(superseded_by)),
        new_contradiction_ids=tuple(
            sorted(item.contradiction_id for item in new_contradictions)),
        changed_fields=tuple(sorted(changed_fields)),
        new_events=new_events,
        revision_advanced=True)
