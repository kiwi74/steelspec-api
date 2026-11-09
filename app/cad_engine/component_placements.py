"""REVIEWED ASSEMBLY COMPONENT PLACEMENT — a HUMAN decision in a declared frame.

WHAT THIS IS
============
One immutable record of a reviewer's placement decision for ONE component of ONE assembly:
a member or a plate, identified by a namespaced component id and an occurrence (so a mark
used more than once can be placed more than once), transformed by the SAME six numbers the
engine already uses (`x, y, z` mm; `rotation_x/y/z` degrees; `cq.Location` convention), in a
project coordinate frame referenced by id.

WHY A SEPARATE RECORD
=====================
`member_position_decisions` (J63E2) is durable and frame-bound, but it is member-only,
per-mark (no occurrence), and has no component kind, assembly scope or contact reference. This
record adds those facts WITHOUT changing that table, without a migration, and without a second
transform convention: `rigid_kwargs()` returns exactly the kwargs `MemberPlacement` and
`ConnectionLocation` already accept.

TWO PROVENANCE AXES, NEVER MERGED
=================================
- `geometry_provenance` says how the component's LOCAL geometry was established:
  `HUMAN_REVIEWED` (a human transcribed/verified a source cell), `AI_EXTRACTED` (a capture
  observation), or `HUMAN_SUPPLEMENTED` (a reviewer supplied a missing dimension).
- `placement_provenance` says how the SIX NUMBERS were established. The corpus contains no
  source coordinate or orientation for any assembly, so a supplied placement is
  `HUMAN_SUPPLEMENTED` (or `DERIVED_FROM_ATTACHMENT_PLACEMENTS` where the existing derived
  transform is the authority). It is NEVER labelled source-derived: no such label exists.

CONTACT IS A REFERENCE, NOT A PLACEMENT
=======================================
`ComponentContactReference` records WHAT a reviewer says a component bears on (target
component, START/END, LO/HI) and a verbatim source side label (NEA/FAR). It carries no
coordinate. A side label is NEVER converted into a rotation, and contact is never inferred
from proximity or from the transform.

UNRESOLVED IS NOT ZERO
======================
`UNRESOLVED` records that a human examined the placement and could not establish it. It
supplies no numbers and no frame, names the unresolved degrees of freedom, and is never
applied. A partial transform is not stored as SUPPLIED; a supplied transform is complete or
absent.
"""
from __future__ import annotations

import dataclasses
import math
from collections.abc import Mapping, Sequence
from typing import Any

from app.cad_engine.attachment_placement import (
    PLATE_FACE_HI,
    PLATE_FACE_LO,
    SUPPORTED_PLATE_FACE_REFERENCES,
    SURFACE_REFERENCES,
)
from app.cad_engine.member_positions import (
    MAX_ROTATION_DEG,
    MAX_TRANSLATION_MM,
    STATE_SUPPLIED,
    STATE_UNRESOLVED,
    MemberPositionDecision,
)
from app.cad_engine.project_coordinate_frames import FRAME_STATE_CURRENT
from app.cad_engine.reviewed_core import (
    PROVENANCE_DERIVED_FROM_ATTACHMENT_PLACEMENTS,
    PROVENANCE_HUMAN_REVIEWED,
    PROVENANCE_HUMAN_SUPPLEMENTED,
)

__all__ = [
    "COMPONENT_KIND_MEMBER",
    "COMPONENT_KIND_PLATE",
    "COMPONENT_KINDS",
    "PLACEMENT_DOF_NAMES",
    "PLACEMENT_PROVENANCES",
    "PROVENANCE_SYNTHETIC_TEST_FIXTURE",
    "GEOMETRY_PROVENANCES",
    "GEOMETRY_PROVENANCE_AI_EXTRACTED",
    "SIDE_LABELS",
    "PLACEMENT_PROBLEM_PROJECT_MISMATCH",
    "PLACEMENT_PROBLEM_FRAME_NOT_CURRENT",
    "PLACEMENT_PROBLEM_FRAME_MISMATCH",
    "PLACEMENT_PROBLEM_UNKNOWN_COMPONENT",
    "PLACEMENT_PROBLEM_KIND_MISMATCH",
    "PLACEMENT_PROBLEM_DUPLICATE",
    "PLACEMENT_PROBLEM_AMBIGUOUS",
    "PLACEMENT_PROBLEM_UNRESOLVED",
    "PLACEMENT_PROBLEM_MISSING",
    "PLACEMENT_PROBLEM_UNEXPECTED",
    "PLACEMENT_PROBLEM_ASSEMBLY_NOT_STATED",
    "PLACEMENT_PROBLEM_MEMBERSHIP_UNRESOLVED",
    "PLACEMENT_PROBLEM_EXPECTATION_UNKNOWN",
    "PLACEMENT_PROBLEM_TASK_ASSEMBLY_MISMATCH",
    "bind_component_placements_to_assembly",
    "PLACEMENT_PROBLEM_CONTACT_UNKNOWN",
    "PLACEMENT_PROBLEM_CONTACT_VOCABULARY",
    "ANSWER_COMPONENT_PLACEMENTS_VALUE",
    "ANSWER_COMPONENT_PLACEMENTS_FIELDS",
    "COMPONENT_PLACEMENT_ANSWER_FIELDS",
    "COMPONENT_CONTACT_ANSWER_FIELDS",
    "COMPONENT_PLACEMENT_SERVER_OWNED_FIELDS",
    "ComponentContactReference",
    "AssemblyComponentPlacement",
    "ComponentPlacementProjection",
    "rigid_kwargs",
    "component_placements_from_answer",
    "bind_component_placement_answer_to_current_frame",
    "component_placement_answers_from_tasks",
    "from_member_position_decision",
    "component_placement_problems",
    "project_component_placements",
    "placement_manifest_rows",
    "placement_annotation_lines",
]

COMPONENT_KIND_MEMBER = "MEMBER"
COMPONENT_KIND_PLATE = "PLATE"
COMPONENT_KINDS = (COMPONENT_KIND_MEMBER, COMPONENT_KIND_PLATE)

PLACEMENT_DOF_NAMES = (
    "x", "y", "z", "rotation_x", "rotation_y", "rotation_z")

GEOMETRY_PROVENANCE_AI_EXTRACTED = "AI_EXTRACTED"
GEOMETRY_PROVENANCES = (
    PROVENANCE_HUMAN_REVIEWED,
    GEOMETRY_PROVENANCE_AI_EXTRACTED,
    PROVENANCE_HUMAN_SUPPLEMENTED,
)
#: The source corpus contains NO component coordinate or orientation. A placement is a human
#: decision (or the existing attachment-placement derivation), never a source-read value. The
#: SYNTHETIC label exists so a generic fixture can never be mistaken for a reviewed placement.
PROVENANCE_SYNTHETIC_TEST_FIXTURE = "SYNTHETIC_TEST_FIXTURE"
PLACEMENT_PROVENANCES = (
    PROVENANCE_HUMAN_SUPPLEMENTED,
    PROVENANCE_DERIVED_FROM_ATTACHMENT_PLACEMENTS,
    PROVENANCE_SYNTHETIC_TEST_FIXTURE,
)
SIDE_LABELS = ("NEA", "FAR")

PLACEMENT_PROBLEM_PROJECT_MISMATCH = "PLACEMENT_PROJECT_MISMATCH"
PLACEMENT_PROBLEM_FRAME_NOT_CURRENT = "PLACEMENT_FRAME_NOT_CURRENT"
PLACEMENT_PROBLEM_FRAME_MISMATCH = "PLACEMENT_FRAME_MISMATCH"
PLACEMENT_PROBLEM_UNKNOWN_COMPONENT = "PLACEMENT_UNKNOWN_COMPONENT"
PLACEMENT_PROBLEM_KIND_MISMATCH = "PLACEMENT_KIND_MISMATCH"
PLACEMENT_PROBLEM_DUPLICATE = "PLACEMENT_DUPLICATE"
PLACEMENT_PROBLEM_AMBIGUOUS = "PLACEMENT_AMBIGUOUS"
PLACEMENT_PROBLEM_UNRESOLVED = "PLACEMENT_UNRESOLVED"
PLACEMENT_PROBLEM_MISSING = "PLACEMENT_MISSING"
#: M8D — an occurrence ABOVE the source-stated quantity. Previously it was applied and
#: drawn as if it were a real component; it is a fabricated occurrence and refuses.
PLACEMENT_PROBLEM_UNEXPECTED = "PLACEMENT_UNEXPECTED_OCCURRENCE"
#: M8G — the placement answer's assembly is not a member set this project's recorded evidence
#: states. A client-provided assembly id is never membership.
PLACEMENT_PROBLEM_ASSEMBLY_NOT_STATED = "PLACEMENT_ASSEMBLY_NOT_STATED"
PLACEMENT_PROBLEM_MEMBERSHIP_UNRESOLVED = "PLACEMENT_MEMBERSHIP_UNRESOLVED"
PLACEMENT_PROBLEM_EXPECTATION_UNKNOWN = "PLACEMENT_EXPECTATION_UNKNOWN"
PLACEMENT_PROBLEM_TASK_ASSEMBLY_MISMATCH = "PLACEMENT_TASK_ASSEMBLY_MISMATCH"

#: M8F — the review-task states a package must distinguish. They are DERIVED from the
#: existing recorded task list; no new persistence and no prose parsing is introduced.
PLACEMENT_STATE_NOT_REQUESTED = "NOT_REQUESTED"
PLACEMENT_STATE_OPEN = "OPEN"
PLACEMENT_STATE_ANSWERED_UNRESOLVED = "ANSWERED_UNRESOLVED"
PLACEMENT_STATE_ANSWERED_REFUSED = "ANSWERED_REFUSED"
PLACEMENT_STATE_ANSWERED_ACCEPTED = "ANSWERED_ACCEPTED"
PLACEMENT_STATE_SUPERSEDED = "SUPERSEDED"


@dataclasses.dataclass(frozen=True)
class ComponentPlacementReviewState:
    """The placement review state of ONE connection, derived from its recorded task."""
    state: str
    review_package_id: str | None = None
    assembly_id: str | None = None
    answered: bool = False
    answer_revision: int | None = None
    problems: tuple[str, ...] = ()
    superseded_revisions: tuple[int, ...] = ()

    @property
    def blocks_package(self) -> bool:
        return self.state in (
            PLACEMENT_STATE_OPEN,
            PLACEMENT_STATE_ANSWERED_UNRESOLVED,
            PLACEMENT_STATE_ANSWERED_REFUSED,
        )


def component_placement_review_state(
    tasks: Sequence[object],
    *,
    review_package_id: str | None = None,
    head_revision: int | None = None,
    projection: "ComponentPlacementProjection | None" = None,
) -> ComponentPlacementReviewState:
    """Classify one connection's placement review from its recorded task list.

    The classification uses only persisted fields: task presence, `resolution`, component
    `decision_state`, and the projection's own problems. An OPEN task is never treated as
    "not required"; an answered-but-not-accepted answer is never treated as accepted.
    A `resolution` present on an OPEN task (or absent on a RESOLVED task) is a
    contradiction and is refused rather than chosen between.
    """
    recorded = None
    for task in tasks:
        if isinstance(task, Mapping):
            task_type = task.get("task_type")
            status = task.get("status")
            resolution = task.get("resolution")
        else:
            task_type = getattr(task, "task_type", None)
            status = getattr(task, "status", None)
            resolution = getattr(task, "resolution", None)
        if task_type != "PROVIDE_COMPONENT_PLACEMENTS":
            continue
        if recorded is not None:
            raise ValueError(
                "one connection carries more than one component-placement task; the "
                "review state is not guessed between them.")
        recorded = (status, resolution)
    if recorded is None:
        return ComponentPlacementReviewState(
            state=PLACEMENT_STATE_NOT_REQUESTED,
            review_package_id=review_package_id)
    status, resolution = recorded
    if resolution is None:
        if status not in (None, "OPEN"):
            raise ValueError(
                f"the component-placement task is {status!r} without a resolution; a "
                "resolved task without an answer is contradictory.")
        return ComponentPlacementReviewState(
            state=PLACEMENT_STATE_OPEN, review_package_id=review_package_id)
    if status == "OPEN":
        raise ValueError(
            "the component-placement task is OPEN but carries a resolution; the recorded "
            "review state is contradictory.")
    answer = resolution.get("answer") if isinstance(resolution, Mapping) \
        else getattr(resolution, "answer", None)
    assembly_id = answer.get("assembly_id") if isinstance(answer, Mapping) else None
    if projection is not None:
        if projection.complete:
            state = PLACEMENT_STATE_ANSWERED_ACCEPTED
        elif any("PLACEMENT_UNRESOLVED" in problem
                 for problem in projection.problems):
            state = PLACEMENT_STATE_ANSWERED_UNRESOLVED
        elif head_revision is not None and projection.review_revision is not None \
                and projection.review_revision < head_revision:
            state = PLACEMENT_STATE_SUPERSEDED
        else:
            state = PLACEMENT_STATE_ANSWERED_REFUSED
        problems = tuple(projection.problems)
    else:
        state = PLACEMENT_STATE_ANSWERED_REFUSED
        problems = ("PLACEMENT_NOT_COMPOSED",)
    return ComponentPlacementReviewState(
        state=state, review_package_id=review_package_id,
        assembly_id=assembly_id if isinstance(assembly_id, str) else None,
        answered=True, problems=problems)
PLACEMENT_PROBLEM_CONTACT_UNKNOWN = "PLACEMENT_CONTACT_TARGET_UNKNOWN"
PLACEMENT_PROBLEM_CONTACT_VOCABULARY = "PLACEMENT_CONTACT_VOCABULARY"

#: The answer a reviewer records for the J22 `PROVIDE_COMPONENT_PLACEMENTS` task. It is
#: ASSEMBLY-scoped: one assembly id and one entry per component occurrence. The project,
#: review revision, reviewer, recorded time, decision id and placement provenance are
#: SERVER-owned and are refused if a client supplies them.
ANSWER_COMPONENT_PLACEMENTS_VALUE = "COMPONENT_PLACEMENTS_VALUE"
ANSWER_COMPONENT_PLACEMENTS_FIELDS = ("assembly_id", "components")
COMPONENT_PLACEMENT_ANSWER_FIELDS = (
    "component_id", "component_kind", "component_mark", "occurrence", "decision_state",
    "rationale", "frame_id", "x_mm", "y_mm", "z_mm", "rotation_x_deg", "rotation_y_deg",
    "rotation_z_deg", "contact", "geometry_provenance", "source_citation",
    "evidence_document_id", "evidence_page", "unresolved_dofs",
)
COMPONENT_CONTACT_ANSWER_FIELDS = (
    "target_component_id", "target_occurrence", "surface_reference",
    "plate_face_reference", "side_label",
)
COMPONENT_PLACEMENT_SERVER_OWNED_FIELDS = (
    "project_id", "review_revision", "reviewer", "recorded_at", "decision_id",
    "placement_provenance",
)
_NUMBER_ANSWER_FIELDS = (
    "x_mm", "y_mm", "z_mm", "rotation_x_deg", "rotation_y_deg", "rotation_z_deg")


def _text(value: object, name: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{name} must be a non-blank string (got {value!r}).")
    return " ".join(value.split())


def _optional_text(value: object, name: str) -> str | None:
    return None if value is None else _text(value, name)


def _number(value: object, name: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{name} must be a real number (got {value!r}).")
    number = float(value)
    if not math.isfinite(number):
        raise ValueError(f"{name} must be finite (got {value!r}).")
    if abs(number) > MAX_TRANSLATION_MM:
        raise ValueError(
            f"{name} {number!r} is outside the recorded ±{MAX_TRANSLATION_MM:g} bound.")
    return number


def _rotation(value: object, name: str) -> float:
    number = _number(value, name)
    if abs(number) > MAX_ROTATION_DEG:
        raise ValueError(
            f"{name} {number!r} is outside the recorded ±{MAX_ROTATION_DEG:g}° bound.")
    return number


@dataclasses.dataclass(frozen=True)
class ComponentContactReference:
    """A reviewed contact/attachment reference — no coordinate, no rotation."""
    target_component_id: str | None = None
    #: The target occurrence when the target mark repeats (1-based), or None when the
    #: assembly has exactly one occurrence of the target.
    target_occurrence: int | None = None
    surface_reference: str | None = None       # START | END (member axial cap)
    plate_face_reference: str | None = None    # LO | HI (plate interface face)
    side_label: str | None = None              # NEA | FAR verbatim; NEVER an angle

    def __post_init__(self) -> None:
        object.__setattr__(self, "target_component_id", _optional_text(
            self.target_component_id, "contact target_component_id"))
        if self.target_occurrence is not None and (
                isinstance(self.target_occurrence, bool)
                or not isinstance(self.target_occurrence, int)
                or self.target_occurrence < 1):
            raise ValueError(
                "contact target_occurrence must be a positive int or None "
                f"(got {self.target_occurrence!r}).")
        if self.surface_reference is not None \
                and self.surface_reference not in SURFACE_REFERENCES:
            raise ValueError(
                f"contact surface_reference must be one of {list(SURFACE_REFERENCES)} "
                f"(got {self.surface_reference!r}).")
        if self.plate_face_reference is not None \
                and self.plate_face_reference not in SUPPORTED_PLATE_FACE_REFERENCES:
            raise ValueError(
                "contact plate_face_reference must be one of "
                f"{list(SUPPORTED_PLATE_FACE_REFERENCES)} (got {self.plate_face_reference!r}).")
        if self.side_label is not None and self.side_label not in SIDE_LABELS:
            raise ValueError(
                f"contact side_label must be one of {list(SIDE_LABELS)} or None "
                f"(got {self.side_label!r}); FAR/NEA is a source side, never a rotation.")
        if self.target_component_id is None and (
                self.surface_reference is not None
                or self.plate_face_reference is not None):
            raise ValueError(
                "a contact face reference requires a target component; a face with no "
                "target is not a relationship.")

    def as_mapping(self) -> dict[str, object]:
        return {
            "target_component_id": self.target_component_id,
            "target_occurrence": self.target_occurrence,
            "surface_reference": self.surface_reference,
            "plate_face_reference": self.plate_face_reference,
            "side_label": self.side_label,
        }


@dataclasses.dataclass(frozen=True)
class AssemblyComponentPlacement:
    """One reviewed placement decision for ONE component occurrence of ONE assembly."""
    project_id: str
    assembly_id: str
    component_id: str
    component_kind: str
    component_mark: str
    occurrence: int = 1
    decision_state: str = STATE_UNRESOLVED
    rationale: str = ""
    review_revision: int = 0
    reviewer: str = ""
    frame_id: str | None = None
    x_mm: float | None = None
    y_mm: float | None = None
    z_mm: float | None = None
    rotation_x_deg: float | None = None
    rotation_y_deg: float | None = None
    rotation_z_deg: float | None = None
    contact: ComponentContactReference | None = None
    placement_provenance: str | None = None
    geometry_provenance: str | None = None
    source_citation: str | None = None
    evidence_document_id: str | None = None
    evidence_page: int | None = None
    unresolved_dofs: tuple[str, ...] = ()
    decision_id: str | None = None
    recorded_at: str | None = None
    #: M8D — the reviewer's own evidence text from the recorded resolution (the
    #: `HumanResolution.evidence`). It is NOT a coordinate or a source dimension; the
    #: manifest records it beside the citation so the evidence is not lost on replay.
    review_evidence: str | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "project_id", _text(self.project_id, "project_id"))
        object.__setattr__(self, "assembly_id", _text(self.assembly_id, "assembly_id"))
        object.__setattr__(self, "component_id", _text(self.component_id, "component_id"))
        object.__setattr__(self, "component_mark", _text(self.component_mark, "component_mark"))
        if self.component_kind not in COMPONENT_KINDS:
            raise ValueError(
                f"component_kind must be one of {list(COMPONENT_KINDS)} "
                f"(got {self.component_kind!r}); kind is never inferred from a mark.")
        if isinstance(self.occurrence, bool) or not isinstance(self.occurrence, int) \
                or self.occurrence < 1:
            raise ValueError(f"occurrence must be a positive int (got {self.occurrence!r}).")
        if self.decision_state not in (STATE_SUPPLIED, STATE_UNRESOLVED):
            raise ValueError(
                f"decision_state must be {STATE_SUPPLIED!r} or {STATE_UNRESOLVED!r} "
                f"(got {self.decision_state!r}).")
        object.__setattr__(self, "rationale", _text(self.rationale, "rationale"))
        if isinstance(self.review_revision, bool) or not isinstance(self.review_revision, int) \
                or self.review_revision < 0:
            raise ValueError(
                f"review_revision must be a non-negative int (got {self.review_revision!r}).")
        object.__setattr__(self, "reviewer", _text(self.reviewer, "reviewer"))
        if self.geometry_provenance not in GEOMETRY_PROVENANCES:
            raise ValueError(
                f"geometry_provenance must be one of {list(GEOMETRY_PROVENANCES)} "
                f"(got {self.geometry_provenance!r}); a local geometry fact is never unlabelled.")
        if self.contact is not None and not isinstance(
                self.contact, ComponentContactReference):
            raise ValueError(
                "contact must be a ComponentContactReference or None "
                f"(got {self.contact!r}).")
        numbers = (
            self.x_mm, self.y_mm, self.z_mm,
            self.rotation_x_deg, self.rotation_y_deg, self.rotation_z_deg)

        if self.decision_state == STATE_SUPPLIED:
            if any(value is None for value in numbers):
                raise ValueError(
                    "a SUPPLIED placement requires all six values; a partial transform is "
                    "not a placement (record UNRESOLVED with the missing DOFs instead).")
            for name, value in zip(PLACEMENT_DOF_NAMES[:3], numbers[:3]):
                _number(value, name)
            for name, value in zip(PLACEMENT_DOF_NAMES[3:], numbers[3:]):
                _rotation(value, name)
            object.__setattr__(self, "frame_id", _text(self.frame_id, "frame_id"))
            if self.placement_provenance not in PLACEMENT_PROVENANCES:
                raise ValueError(
                    "placement_provenance must be one of "
                    f"{list(PLACEMENT_PROVENANCES)} (got {self.placement_provenance!r}); "
                    "the source corpus contains no coordinate, so a placement is never "
                    "labelled source-derived.")
            object.__setattr__(self, "source_citation", _text(
                self.source_citation, "source_citation"))
            if self.unresolved_dofs:
                raise ValueError(
                    "a SUPPLIED placement cannot also name unresolved DOFs.")
        else:
            if any(value is not None for value in numbers) or self.frame_id is not None:
                raise ValueError(
                    "an UNRESOLVED placement supplies no values and no frame; a partial "
                    "transform is not stored as unresolved.")
            if self.placement_provenance is not None:
                raise ValueError(
                    "an UNRESOLVED placement owns no placement provenance.")
            unknown = [name for name in self.unresolved_dofs
                       if name not in PLACEMENT_DOF_NAMES]
            if unknown:
                raise ValueError(
                    f"unresolved_dofs names {unknown}; the closed set is "
                    f"{list(PLACEMENT_DOF_NAMES)}.")
            if not self.unresolved_dofs:
                raise ValueError(
                    "an UNRESOLVED placement must name at least one unresolved DOF.")
        if self.evidence_page is not None:
            if isinstance(self.evidence_page, bool) or not isinstance(
                    self.evidence_page, int) or self.evidence_page < 1:
                raise ValueError(
                    f"evidence_page must be a positive int or None "
                    f"(got {self.evidence_page!r}).")
            if self.evidence_document_id is None:
                raise ValueError(
                    "evidence_page requires evidence_document_id (both or neither).")
        elif self.evidence_document_id is not None:
            raise ValueError(
                "evidence_document_id requires evidence_page (both or neither).")

    @property
    def supplied(self) -> bool:
        return self.decision_state == STATE_SUPPLIED

    def rigid_kwargs(self) -> dict[str, float] | None:
        if not self.supplied:
            return None
        return {
            "x": float(self.x_mm),
            "y": float(self.y_mm),
            "z": float(self.z_mm),
            "rotation_x": float(self.rotation_x_deg),
            "rotation_y": float(self.rotation_y_deg),
            "rotation_z": float(self.rotation_z_deg),
        }


def rigid_kwargs(placement: AssemblyComponentPlacement) -> dict[str, float] | None:
    """The exact kwargs `MemberPlacement`/`ConnectionLocation` accept, or None."""
    if not isinstance(placement, AssemblyComponentPlacement):
        raise TypeError(
            f"placement must be an AssemblyComponentPlacement (got {type(placement).__name__}).")
    return placement.rigid_kwargs()


def from_member_position_decision(
    decision: MemberPositionDecision,
    *,
    project_id: str,
    assembly_id: str,
    component_id: str,
    component_kind: str = COMPONENT_KIND_MEMBER,
    occurrence: int = 1,
    contact: ComponentContactReference | None = None,
    geometry_provenance: str,
    source_citation: str | None = None,
    unresolved_dofs: tuple[str, ...] = PLACEMENT_DOF_NAMES,
) -> AssemblyComponentPlacement:
    """Project one EXISTING J63E2 member-position decision into this record.

    The member-position record is the durable, frame-bound, resumption-read store. This
    function adds the assembly scope, occurrence and component kind IN MEMORY; it does not
    persist an assembly row and does not weaken the decision: a SUPPLIED decision keeps its
    six numbers/frame, and an UNRESOLVED one stays unresolved.
    """
    if not isinstance(decision, MemberPositionDecision):
        raise TypeError(
            "decision must be a MemberPositionDecision (got "
            f"{type(decision).__name__}).")
    supplied = decision.decision_state == STATE_SUPPLIED
    citation = source_citation
    if supplied and citation is None:
        raise ValueError(
            "a SUPPLIED member position projected into an assembly record requires an "
            "explicit source_citation; the decision's rationale is not a source citation.")
    return AssemblyComponentPlacement(
        project_id=project_id,
        assembly_id=assembly_id,
        component_id=component_id,
        component_kind=component_kind,
        component_mark=decision.member_mark,
        occurrence=occurrence,
        decision_state=decision.decision_state,
        rationale=decision.rationale,
        review_revision=decision.review_revision,
        reviewer=decision.reviewer,
        frame_id=decision.frame_id if supplied else None,
        x_mm=decision.x_mm if supplied else None,
        y_mm=decision.y_mm if supplied else None,
        z_mm=decision.z_mm if supplied else None,
        rotation_x_deg=decision.rotation_x_deg if supplied else None,
        rotation_y_deg=decision.rotation_y_deg if supplied else None,
        rotation_z_deg=decision.rotation_z_deg if supplied else None,
        contact=contact,
        placement_provenance=(
            PROVENANCE_HUMAN_SUPPLEMENTED if supplied else None),
        geometry_provenance=geometry_provenance,
        source_citation=citation if supplied else None,
        evidence_document_id=decision.evidence_document_id,
        evidence_page=decision.evidence_page,
        unresolved_dofs=() if supplied else tuple(unresolved_dofs),
        decision_id=decision.decision_id,
        recorded_at=decision.recorded_at,
    )


def _answer_mapping(value: object, where: str) -> Mapping:
    if not isinstance(value, Mapping):
        raise ValueError(
            f"{ANSWER_COMPONENT_PLACEMENTS_VALUE} {where} must be a mapping (got "
            f"{type(value).__name__}).")
    return value


def _answer_contact(value: object, where: str) -> ComponentContactReference | None:
    if value is None:
        return None
    contact = _answer_mapping(value, where)
    unknown = sorted(set(contact) - set(COMPONENT_CONTACT_ANSWER_FIELDS))
    if unknown:
        raise ValueError(
            f"{ANSWER_COMPONENT_PLACEMENTS_VALUE} {where} carries unrecognised keys "
            f"{unknown}; a contact reference is a closed vocabulary.")
    return ComponentContactReference(**dict(contact))


def component_placements_from_answer(
    answer: object,
    *,
    project_id: str,
    assembly_id: str | None = None,
    review_revision: int = 0,
    reviewer: str = "",
    decision_id: str | None = None,
    recorded_at: str | None = None,
    review_evidence: str | None = None,
) -> tuple[AssemblyComponentPlacement, ...]:
    """Build the reviewed placement records from ONE recorded answer, or refuse.

    The answer states only what a reviewer may decide: the assembly, one entry per
    component occurrence, the six numbers, the frame, both provenances and the evidence.
    Project, review revision, reviewer, recorded time, decision id and placement
    provenance are SERVER-owned; a client-supplied one is refused by name, never ignored.

    A component id must be the namespaced `KIND:MARK` of its own kind and mark, so a
    record cannot print one mark beside another component's transform. Duplicate
    `(component_id, occurrence)` entries are refused: an occurrence is placed once.
    """
    payload = _answer_mapping(answer, "answer")
    unknown = sorted(set(payload) - set(ANSWER_COMPONENT_PLACEMENTS_FIELDS))
    missing = sorted(set(ANSWER_COMPONENT_PLACEMENTS_FIELDS) - set(payload))
    if unknown:
        raise ValueError(
            f"{ANSWER_COMPONENT_PLACEMENTS_VALUE} carries unrecognised top-level keys "
            f"{unknown}.")
    if missing:
        raise ValueError(
            f"{ANSWER_COMPONENT_PLACEMENTS_VALUE} is missing required top-level keys "
            f"{missing}.")
    stated_assembly = _text(payload["assembly_id"], "assembly_id")
    if assembly_id is not None and _text(assembly_id, "assembly_id") != stated_assembly:
        raise ValueError(
            f"{ANSWER_COMPONENT_PLACEMENTS_VALUE} names assembly {stated_assembly!r}, but "
            f"the task/request names {assembly_id!r}; a placement is recorded against "
            "exactly one assembly.")
    entries = payload["components"]
    if isinstance(entries, (str, bytes)) or not isinstance(entries, Sequence) \
            or not entries:
        raise ValueError(
            f"{ANSWER_COMPONENT_PLACEMENTS_VALUE} components must be a non-empty sequence "
            f"of placement mappings (got {entries!r}).")
    records: list[AssemblyComponentPlacement] = []
    seen: set[tuple[str, int]] = set()
    for index, entry in enumerate(entries, start=1):
        where = f"components[{index}]"
        mapping = _answer_mapping(entry, where)
        owned = sorted(set(mapping) & set(COMPONENT_PLACEMENT_SERVER_OWNED_FIELDS))
        if owned:
            raise ValueError(
                f"{ANSWER_COMPONENT_PLACEMENTS_VALUE} {where} names server-owned field(s) "
                f"{owned}; the project, revision, reviewer, recorded time, decision id and "
                "placement provenance are decided by the server.")
        unknown = sorted(set(mapping) - set(COMPONENT_PLACEMENT_ANSWER_FIELDS))
        if unknown:
            raise ValueError(
                f"{ANSWER_COMPONENT_PLACEMENTS_VALUE} {where} carries unrecognised "
                f"field(s) {unknown}.")
        values = dict(mapping)
        values["contact"] = _answer_contact(values.get("contact"), f"{where}.contact")
        kind = values.get("component_kind")
        mark = values.get("component_mark")
        component_id = values.get("component_id")
        if isinstance(kind, str) and isinstance(mark, str):
            expected_id = f"{kind}:{mark}"
            if component_id != expected_id:
                raise ValueError(
                    f"{ANSWER_COMPONENT_PLACEMENTS_VALUE} {where} component_id "
                    f"{component_id!r} is not the namespaced identity of its own kind and "
                    f"mark ({expected_id!r}); identity is never re-labelled.")
        if "decision_state" not in values:
            raise ValueError(
                f"{ANSWER_COMPONENT_PLACEMENTS_VALUE} {where} must state decision_state "
                f"({STATE_SUPPLIED!r} or {STATE_UNRESOLVED!r}); it is never defaulted.")
        supplied = values["decision_state"] == STATE_SUPPLIED
        values.setdefault("rationale", "")
        values.setdefault("unresolved_dofs", ())
        if isinstance(values["unresolved_dofs"], (str, bytes)) \
                or not isinstance(values["unresolved_dofs"], Sequence):
            raise ValueError(
                f"{ANSWER_COMPONENT_PLACEMENTS_VALUE} {where} unresolved_dofs must be a "
                "sequence of DOF names.")
        values["unresolved_dofs"] = tuple(values["unresolved_dofs"])
        record = AssemblyComponentPlacement(
            project_id=project_id,
            assembly_id=stated_assembly,
            review_revision=review_revision,
            reviewer=reviewer,
            decision_id=decision_id,
            recorded_at=recorded_at,
            review_evidence=review_evidence,
            placement_provenance=(
                PROVENANCE_HUMAN_SUPPLEMENTED if supplied else None),
            **values,
        )
        key = (record.component_id, record.occurrence)
        if key in seen:
            raise ValueError(
                f"{PLACEMENT_PROBLEM_DUPLICATE}:{record.assembly_id}/{record.component_id}/"
                f"{record.occurrence}; an occurrence is placed once in one answer, so "
                "duplicate entries are refused rather than silently collapsed.")
        seen.add(key)
        records.append(record)
    return tuple(records)


def bind_component_placement_answer_to_current_frame(
    answer: object,
    *,
    current_frame_state: str,
    current_frame_id: str | None,
) -> tuple[object | None, str | None]:
    """Compare one placement answer with the project's OWN current frame, or say why not.

    M8D — this is COMPARE-ONLY. It never rewrites a frame id, never declares a frame and
    never interprets coordinates under a new frame. A SUPPLIED entry must name exactly the
    current frame; an UNRESOLVED entry must name none. Any other state or shape is refused
    before the answer can be recorded.
    """
    if current_frame_state != FRAME_STATE_CURRENT:
        return None, (
            f"the project's coordinate frame is {current_frame_state}, so no frame is in "
            "force")
    if not isinstance(current_frame_id, str) or not current_frame_id.strip():
        return None, "the project's current frame has no usable identity"
    if not isinstance(answer, Mapping):
        return None, "the component placement answer is not an object"
    entries = answer.get("components")
    if isinstance(entries, (str, bytes)) or not isinstance(entries, Sequence) \
            or not entries:
        return None, "the component placement answer carries no components"
    bound: list[dict[str, object]] = []
    for index, entry in enumerate(entries, start=1):
        if not isinstance(entry, Mapping):
            return None, f"component placement {index} is not an object"
        state = entry.get("decision_state")
        frame = entry.get("frame_id")
        if state == STATE_SUPPLIED:
            if not isinstance(frame, str) or not frame.strip():
                return None, f"component placement {index} names no frame identity"
            if frame != current_frame_id:
                return None, (
                    f"component placement {index} names frame {frame!r}, but the frame in "
                    f"force is {current_frame_id!r}")
        elif state == STATE_UNRESOLVED:
            if frame is not None:
                return None, (
                    f"component placement {index} is UNRESOLVED and must carry no frame "
                    f"identity (got {frame!r})")
        else:
            return None, (
                f"component placement {index} states decision_state {state!r}; it must be "
                f"{STATE_SUPPLIED!r} or {STATE_UNRESOLVED!r}")
        bound.append(dict(entry))
    copied = dict(answer)
    copied["components"] = bound
    return copied, None


def component_placement_answers_from_tasks(
    tasks: Sequence[object],
) -> tuple[Mapping[str, object], ...]:
    """Every RECORDED component-placement answer carried by a task sequence.

    Accepts the live task dataclasses and their persisted mapping form (J22 stores tasks
    as JSON). A task of the placement type whose recorded resolution is missing or not a
    mapping is refused: an answered task is never silently skipped, and an OPEN task simply
    records that no placement was supplied yet.
    """
    answers: list[Mapping[str, object]] = []
    for index, task in enumerate(tasks):
        if isinstance(task, Mapping):
            task_type = task.get("task_type")
            answer_type = task.get("answer_type")
            resolution = task.get("resolution")
        else:
            task_type = getattr(task, "task_type", None)
            answer_type = getattr(task, "answer_type", None)
            resolution = getattr(task, "resolution", None)
        if task_type != "PROVIDE_COMPONENT_PLACEMENTS":
            continue
        if answer_type != ANSWER_COMPONENT_PLACEMENTS_VALUE:
            raise ValueError(
                f"task[{index}] is a component-placement task with answer type "
                f"{answer_type!r}, not {ANSWER_COMPONENT_PLACEMENTS_VALUE!r}; the "
                "recorded request is never guessed from a contradictory task.")
        if resolution is None:
            continue
        if isinstance(resolution, Mapping):
            answer = resolution.get("answer")
        else:
            answer = getattr(resolution, "answer", None)
        if isinstance(answer, Mapping) and isinstance(
                answer.get("__tuple__"), (list, tuple)):
            answer = answer["__tuple__"]
        if not isinstance(answer, Mapping):
            raise ValueError(
                f"task[{index}] records a component-placement resolution whose answer is "
                "not a mapping; a recorded placement is never guessed.")
        answers.append(answer)
    return tuple(answers)


def _known_kind(known_components: Mapping[str, str], component_id: str) -> str | None:
    kind = known_components.get(component_id)
    return kind if isinstance(kind, str) else None


def _governing(records: Sequence[AssemblyComponentPlacement]):
    """The governing record per (project, assembly, component, occurrence), plus refusals.

    Returns `(governing, ambiguous, duplicate)`. The key includes the PROJECT, so two projects
    can never govern one another. At the same highest revision, identical full records are a
    DUPLICATE (reported, not silently collapsed) and any difference in ANY field is AMBIGUOUS.
    """
    groups: dict[tuple[str, str, str, int], list[AssemblyComponentPlacement]] = {}
    for record in records:
        if not isinstance(record, AssemblyComponentPlacement):
            raise TypeError(
                "placements must contain AssemblyComponentPlacement values (got "
                f"{type(record).__name__}).")
        groups.setdefault(
            (record.project_id, record.assembly_id, record.component_id,
             record.occurrence), []).append(record)
    governing: dict[tuple[str, str, str, int], AssemblyComponentPlacement] = {}
    ambiguous: set[tuple[str, str, str, int]] = set()
    duplicate: set[tuple[str, str, str, int]] = set()
    for key, group in groups.items():
        highest = max(record.review_revision for record in group)
        top = [record for record in group if record.review_revision == highest]
        if len(top) > 1:
            first = top[0]
            if all(record == first for record in top[1:]):
                duplicate.add(key)
            else:
                ambiguous.add(key)
            continue
        governing[key] = top[0]
    return governing, ambiguous, duplicate


def bind_component_placements_to_assembly(
    records: Sequence[AssemblyComponentPlacement],
    *,
    schedule,
    known_components: Mapping[str, str],
    check_occurrences: bool = True,
) -> tuple[tuple[str, ...], dict[str, int]]:
    """Bind placement records to the project's AUTHORITATIVE assembly schedule.

    `schedule` is the existing `AssemblySchedule` composed from the project's recorded pages
    and approved membership decisions. A client-provided assembly id is never membership: every
    placed component must be a row this assembly states (or a row an approved decision places
    here), the row must carry an uncontested positive quantity, and every occurrence must fall
    within that quantity. The returned expected-occurrence map is the schedule's own quantity
    for each connection component; it is never defaulted to one.

    Returns `(problems, expected_occurrences)`. Problems are accumulated, never raised.
    """
    problems: list[str] = []
    expected: dict[str, int] = {}
    rows = tuple(getattr(schedule, "rows", ()) or ())
    reference = getattr(schedule, "assembly_reference", None)
    if not rows:
        return (
            f"{PLACEMENT_PROBLEM_ASSEMBLY_NOT_STATED}:{reference or 'UNKNOWN'}",
        ), {}
    by_token: dict[str, object] = {}
    for row in rows:
        for token in (getattr(row, "mark", None),
                      *(getattr(row, "drawing_tokens", ()) or ())):
            if isinstance(token, str) and token:
                by_token.setdefault(token, row)

    def row_problem(component_id: str, mark: str) -> str | None:
        row = by_token.get(mark)
        if row is None:
            return (
                f"{PLACEMENT_PROBLEM_MEMBERSHIP_UNRESOLVED}:{reference}/{mark}"
                ":MARK_NOT_STATED")
        if not getattr(row, "placed", False):
            reason = getattr(row, "membership_reason", "UNRESOLVED")
            return (
                f"{PLACEMENT_PROBLEM_MEMBERSHIP_UNRESOLVED}:{reference}/{mark}:{reason}")
        quantity = getattr(row, "quantity", None)
        if not isinstance(quantity, int) or isinstance(quantity, bool) or quantity < 1:
            return f"{PLACEMENT_PROBLEM_EXPECTATION_UNKNOWN}:{component_id}"
        conflicts = tuple(getattr(row, "unresolved_conflicts", ()) or ())
        if any("quantity" in str(conflict).lower() for conflict in conflicts):
            return f"{PLACEMENT_PROBLEM_EXPECTATION_UNKNOWN}:{component_id}"
        return None

    for component_id in known_components:
        kind, separator, mark = component_id.partition(":")
        if not separator or not mark:
            problems.append(
                f"{PLACEMENT_PROBLEM_MEMBERSHIP_UNRESOLVED}:{reference}/{component_id}"
                ":MALFORMED_COMPONENT_ID")
            continue
        reason = row_problem(component_id, mark)
        if reason is not None:
            problems.append(reason)
            continue
        expected[component_id] = int(getattr(by_token[mark], "quantity"))

    for record in records:
        reason = row_problem(record.component_id, record.component_mark)
        if reason is not None:
            problems.append(reason)
            continue
        if not check_occurrences:
            continue
        quantity = int(getattr(by_token[record.component_mark], "quantity"))
        if record.occurrence > quantity:
            problems.append(
                f"{PLACEMENT_PROBLEM_UNEXPECTED}:{record.assembly_id}/"
                f"{record.component_id}/{record.occurrence} (source states {quantity})")
    return tuple(dict.fromkeys(problems)), expected


def component_placement_problems(
    placements: Sequence[AssemblyComponentPlacement],
    *,
    known_components: Mapping[str, str],
    current_frame_id: str | None,
    current_frame_state: str,
    assembly_id: str | None = None,
    expected_occurrences: Mapping[str, int] | None = None,
    project_id: str | None = None,
) -> tuple[str, ...]:
    """Every reason these placements are not an applicable assembly record, or `()`.

    `known_components` maps component id -> kind. `assembly_id` scopes the check to ONE
    assembly (records for another assembly are neither applied nor counted). `project_id`
    scopes it to ONE project: a record bearing another project's id is reported and never
    applied, so two projects cannot govern one another. The frame state must be CURRENT.
    `expected_occurrences` maps component id -> the number of occurrences the source states
    (default 1); EVERY occurrence in 1..N is required, so a repeated mark with only
    occurrence 1 supplied is reported missing.
    """
    problems: list[str] = []
    if current_frame_state != FRAME_STATE_CURRENT:
        problems.append(f"{PLACEMENT_PROBLEM_FRAME_NOT_CURRENT}:{current_frame_state}")
    if project_id is not None:
        foreign = sorted({
            (record.assembly_id, record.component_id, record.occurrence)
            for record in placements
            if record.project_id != project_id
            and (assembly_id is None or record.assembly_id == assembly_id)})
        for asm, component_id, occurrence in foreign:
            problems.append(
                f"{PLACEMENT_PROBLEM_PROJECT_MISMATCH}:{asm}/{component_id}/{occurrence}")
    scoped = tuple(
        record for record in placements
        if (assembly_id is None or record.assembly_id == assembly_id)
        and (project_id is None or record.project_id == project_id))
    governing, ambiguous, duplicate = _governing(scoped)
    for project_id, asm, component_id, occurrence in sorted(ambiguous):
        problems.append(
            f"{PLACEMENT_PROBLEM_AMBIGUOUS}:{asm}/{component_id}/{occurrence}")
    for project_id, asm, component_id, occurrence in sorted(duplicate):
        problems.append(
            f"{PLACEMENT_PROBLEM_DUPLICATE}:{asm}/{component_id}/{occurrence}")
    for (project_id, asm, component_id, occurrence), record in sorted(governing.items()):
        kind = _known_kind(known_components, component_id)
        if kind is None:
            problems.append(
                f"{PLACEMENT_PROBLEM_UNKNOWN_COMPONENT}:{asm}/{component_id}")
            continue
        if kind != record.component_kind:
            problems.append(
                f"{PLACEMENT_PROBLEM_KIND_MISMATCH}:{asm}/{component_id}")
        if record.contact is not None:
            target = record.contact.target_component_id
            target_occurrences = [
                key[3] for key in governing
                if target is not None and key[2] == target]
            if target is not None and _known_kind(known_components, target) is None:
                problems.append(
                    f"{PLACEMENT_PROBLEM_CONTACT_UNKNOWN}:{asm}/{component_id}->{target}")
            elif target is not None and record.contact.target_occurrence is None                     and len(target_occurrences) > 1:
                problems.append(
                    f"{PLACEMENT_PROBLEM_CONTACT_VOCABULARY}:{asm}/{component_id}->{target}"
                    " (target occurrence is ambiguous)")
        expected_count = 1 if expected_occurrences is None else int(
            expected_occurrences.get(component_id, 1))
        if occurrence > expected_count:
            problems.append(
                f"{PLACEMENT_PROBLEM_UNEXPECTED}:{asm}/{component_id}/{occurrence}"
                f" (source states {expected_count})")
        if not record.supplied:
            problems.append(
                f"{PLACEMENT_PROBLEM_UNRESOLVED}:{asm}/{component_id}/{occurrence}")
            continue
        if current_frame_id is None or record.frame_id != current_frame_id:
            problems.append(
                f"{PLACEMENT_PROBLEM_FRAME_MISMATCH}:{asm}/{component_id}")
    applied_keys = {
        (key[1], key[2], key[3])
        for key, record in governing.items() if record.supplied}
    for component_id in sorted(known_components):
        expected = 1 if expected_occurrences is None else int(
            expected_occurrences.get(component_id, 1))
        for occurrence in range(1, expected + 1):
            if (assembly_id, component_id, occurrence) not in applied_keys:
                problems.append(
                    f"{PLACEMENT_PROBLEM_MISSING}:{assembly_id or '*'}/"
                    f"{component_id}/{occurrence}")
    return tuple(problems)


@dataclasses.dataclass(frozen=True)
class ComponentPlacementProjection:
    """The applied placements, every refusal reason, and the context it was validated in.

    M8D — the context is carried so a package cannot accept a projection that was
    validated for a different project/assembly/frame. `complete` is derived, never trusted
    from a caller: it is true only when records were applied and there is no problem.
    """
    applied: tuple[AssemblyComponentPlacement, ...]
    problems: tuple[str, ...]
    project_id: str | None = None
    assembly_id: str | None = None
    frame_id: str | None = None
    known_components: tuple[tuple[str, str], ...] = ()
    expected_occurrences: tuple[tuple[str, int], ...] = ()
    #: M8E — the connection/revision the projection was validated for, and the verified
    #: placement artifact's exact identity. Empty for projections built outside the
    #: production composition, so existing callers are unchanged.
    connection_id: str | None = None
    review_revision: int | None = None
    artifact_sha256: str | None = None
    artifact_drawing_number: str | None = None
    artifact_filename: str | None = None
    artifact_verified: bool = False

    @property
    def complete(self) -> bool:
        return bool(self.applied) and not self.problems


def project_component_placements(
    placements: Sequence[AssemblyComponentPlacement],
    *,
    known_components: Mapping[str, str],
    current_frame_id: str | None,
    current_frame_state: str,
    assembly_id: str | None = None,
    expected_occurrences: Mapping[str, int] | None = None,
    project_id: str | None = None,
) -> ComponentPlacementProjection:
    """Apply the governing SUPPLIED placements; never default, never partially apply.

    Nothing is applied unless the frame is CURRENT and the record's exact frame matches it.
    A caller that holds a requirement must check `problems`/`complete`; `.applied` is never
    a substitute for that.
    """
    problems = component_placement_problems(
        placements, known_components=known_components,
        current_frame_id=current_frame_id, current_frame_state=current_frame_state,
        assembly_id=assembly_id, expected_occurrences=expected_occurrences,
        project_id=project_id)
    scoped = tuple(
        record for record in placements
        if (assembly_id is None or record.assembly_id == assembly_id)
        and (project_id is None or record.project_id == project_id))
    governing, _ambiguous, _duplicate = _governing(scoped)
    applied = tuple(
        record for _key, record in sorted(governing.items())
        if current_frame_state == FRAME_STATE_CURRENT
        and record.supplied and record.frame_id == current_frame_id
        and _known_kind(known_components, record.component_id) == record.component_kind)
    return ComponentPlacementProjection(
        applied=applied, problems=problems,
        project_id=project_id, assembly_id=assembly_id,
        frame_id=current_frame_id,
        known_components=tuple(sorted(known_components.items())),
        expected_occurrences=tuple(sorted(
            (key, 1 if expected_occurrences is None
             else int(expected_occurrences.get(key, 1)))
            for key in known_components)),
    )


def placement_manifest_rows(
    placements: Sequence[AssemblyComponentPlacement],
) -> tuple[dict[str, object], ...]:
    """Manifest rows that keep geometry provenance and placement provenance distinct."""
    rows: list[dict[str, object]] = []
    for record in placements:
        rows.append({
            "assembly_id": record.assembly_id,
            "component_id": record.component_id,
            "component_kind": record.component_kind,
            "component_mark": record.component_mark,
            "occurrence": record.occurrence,
            "decision_state": record.decision_state,
            "frame_id": record.frame_id,
            "translation_mm": (
                [record.x_mm, record.y_mm, record.z_mm] if record.supplied else None),
            "rotation_deg": (
                [record.rotation_x_deg, record.rotation_y_deg, record.rotation_z_deg]
                if record.supplied else None),
            "contact": record.contact.as_mapping() if record.contact is not None else None,
            "geometry_provenance": record.geometry_provenance,
            "placement_provenance": record.placement_provenance,
            "unresolved_dofs": list(record.unresolved_dofs),
            "source_citation": record.source_citation,
            "evidence_document_id": record.evidence_document_id,
            "evidence_page": record.evidence_page,
            "review_evidence": record.review_evidence,
            "recorded_at": record.recorded_at,
            "review_revision": record.review_revision,
            "reviewer": record.reviewer,
            "decision_id": record.decision_id,
            "statement": (
                "Geometry provenance and placement provenance are separate. The source "
                "corpus contains no component coordinate or orientation; every SUPPLIED "
                "transform is a HUMAN decision, never a source-derived fact."),
        })
    return tuple(rows)


def placement_annotation_lines(
    placements: Sequence[AssemblyComponentPlacement],
) -> tuple[str, ...]:
    """The rows a drawing may print for each reviewed component placement.

    They state the human decision explicitly and never imply a source coordinate.
    """
    lines: list[str] = []
    for record in placements:
        label = (f"{record.component_kind}:{record.component_mark} "
                 f"#{record.occurrence}")
        if record.supplied:
            citation = record.source_citation or "NOT STATED"
            lines.append(
                f"COMPONENT PLACEMENT — ASSEMBLY {record.assembly_id} — {label} "
                f"X {record.x_mm:g} Y {record.y_mm:g} Z {record.z_mm:g} mm "
                f"RX/RY/RZ {record.rotation_x_deg:g}/{record.rotation_y_deg:g}/"
                f"{record.rotation_z_deg:g} deg FRAME {record.frame_id} "
                f"PLACEMENT {record.placement_provenance} "
                f"GEOMETRY {record.geometry_provenance} "
                f"DECISION {record.decision_id or 'NOT RECORDED'} "
                f"REVIEWER {record.reviewer} REV {record.review_revision} "
                f"CITATION {citation} — HUMAN DECISION; NO SOURCE COORDINATE EXISTS")
        else:
            lines.append(
                f"COMPONENT PLACEMENT — ASSEMBLY {record.assembly_id} — {label} "
                f"UNRESOLVED ({', '.join(record.unresolved_dofs)}) — NOT PLACED")
    return tuple(lines)
