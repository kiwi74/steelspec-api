"""M1.56H2 — SARSFIELD STRUCTURAL DETAIL 32 HUMAN-REVIEWED EVIDENCE.

WHAT THIS MODULE DOES
=====================
It connects the REAL S401 page 12 Detail 32/S102 pixels to a human-reviewable evidence
record, then — and only after an actual authorised review record exists — binds the
confirmed `PageObservation`s to the existing D32 `FieldSource`s.

It does NOT declare D32 fabrication-ready.  D32 remains Gate A valid, Gate B
insufficient, Gate C incomplete-review allowed and Gate D REFUSED.  Confirming a visible
call-out does not resolve hole diameter, hole coordinates, physical quantity, steel grade,
weld evidence, structured approval or a fabrication mark.

THE FOUR VISIBLE FACTS
======================
The reviewed region is `app.accuracy.sarsfield_regions.DETAIL_32_REGION` on S401 page 12:

    150x80x6 CLEAT
    2 - M20 8.8/S BOLTS
    200UB30
    200 PFC

The third requested observation, "200UB30 / 200 PFC", is carried as TWO facts because the
drawing prints two member labels and a reviewer must be able to confirm or reject each one
separately.  No other engineering property is inferred.

THE AI CAPTURE
==============
The existing AI capture omitted the cleat dimensions.  This module does not claim
otherwise: every task's `current_ai_value` is None, and the only source of each visible fact
is the reviewed region on the real drawing, inspected by a human.  A synthetic reviewer in a
test is NOT real confirmation and is never written into the review artifact.

REVIEW TASKS
============
Each observation becomes an existing `ExceptionResolutionTask` (`app.cad_engine.
exception_resolution`) with the H2-local task type `CONFIRM_DETAIL32_VISIBLE_FACT` and answer
type `CONFIRM_OR_REJECT`.  The task carries the page, rectangle, page/crop hashes and the exact
visible fact.  This is an evidence-review task, not a 7AC connection task; it never enters the
connection-review workflow and it changes no connection supplement.

CONFIRMATION
============
`ReviewerConfirmation.from_review_record()` — the H1 adapter over the existing review record's
own `reviewer`, `recorded_at` and `review_revision` fields — is the ONLY way a decision can
carry a confirmation.  A missing reviewer, timestamp, reference or a naive timestamp is
refused.  This module never invents a reviewer, a timestamp or an approval.

BINDING
=======
`bind_detail32_observations()` refuses partial, rejected, unverified or synthetic evidence.
On a complete set of CONFIRM decisions it re-admits and re-verifies each observation, checks
that its source identity is the SAME source identity as the existing D32 `FieldSource`s, and
returns `Detail32FieldBinding` records.  It does not mutate the D32 component record and it
re-checks that Gate D is still REFUSED.

LOCAL ONLY
==========
No database, Supabase, migration, catalogue, deployment, CAD or operational fabrication
drawing.  The review pack and its two PNG crops are local files owned by the caller.

WHY THIS LIVES IN scripts/, NOT app/
====================================
The existing Stage 7L-K guard requires that no module under `app/` import the reviewed-region
audit set (`app/accuracy/sarsfield_regions.py`): region reading must stay out of production.
This is a LOCAL review workflow, not production integration, so it lives beside the other
review scripts and imports both the audit set and the page-observation contract.
"""
from __future__ import annotations

import dataclasses
import json
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from app.accuracy.sarsfield_regions import (
    DETAIL_32_FACTS,
    DETAIL_32_REGION,
    SOURCE_PDF_SHA256,
    VisibleFact,
)
from app.cad_engine.a006_source_registry import SOURCE_ROLE_DESIGN_STRUCTURAL
from app.cad_engine.component_evidence import (
    CLASS_REQUIRES_ENGINEER_CONFIRMATION,
    COMPARISON_NOT_COMPARED,
    CONFLICT_NONE,
    D32_DETAIL_REFERENCE,
    D32_DOCUMENT_NAME,
    D32_DOCUMENT_PAGE_COUNT,
    D32_DOCUMENT_SHA256,
    D32_DRAWING_NUMBER,
    D32_PAGE_NUMBER,
    D32_REVISION,
    D32_SOURCE_ID,
    DISCIPLINE_STRUCTURAL,
    EXTRACTION_RECORDED_SOURCE,
    FIELD_FAMILY_BOLT,
    FIELD_FAMILY_MEMBER_SECTION,
    FIELD_FAMILY_PLATE,
    GATE_D_FABRICATION_REFUSED,
    INTENDED_USE_STRUCTURAL_DESIGN,
    OBSERVATION_KIND_VISUAL,
    PAGE_OBSERVATION_SCHEMA,
    PAGE_OBSERVATION_VERSION,
    PAGE_RENDER_DPI,
    PAGE_VERIFICATION_AWAITING_REVIEW,
    REVIEW_HUMAN_CONFIRMED,
    REVIEW_REQUIRED,
    VALUE_STRING,
    FieldSource,
    ObservationSource,
    PageObservation,
    PageObservationAdmission,
    PageObservationRefused,
    PageObservationVerification,
    ReviewerConfirmation,
    SyntheticFixtureAdmission,
    TypedObservationValue,
    admit_page_observation,
    assess_fabrication_ready,
    d32_evidence,
    observation_fingerprint,
    page_and_crop_image_evidence_with_bytes,
    page_observation_dict,
    require_operational_page_observation,
    verify_page_observation,
)

__all__ = [
    "DETAIL32_REVIEW_SCHEMA",
    "DETAIL32_REVIEW_VERSION",
    "DETAIL32_TASK_TYPE",
    "DETAIL32_ANSWER_TYPE",
    "DETAIL32_DECISION_CONFIRM",
    "DETAIL32_DECISION_REJECT",
    "DETAIL32_DECISIONS",
    "DETAIL32_STATUS_AWAITING_REVIEW",
    "DETAIL32_STATUS_BOUND",
    "DETAIL32_STATUS_REJECTED",
    "DETAIL32_REFUSED_INVALID",
    "DETAIL32_REFUSED_REVIEW_RECORD",
    "DETAIL32_REFUSED_EVIDENCE",
    "DETAIL32_REFUSED_DECISION",
    "DETAIL32_REFUSED_SOURCE_MISMATCH",
    "DETAIL32_REFUSED_D32_PROMOTED",
    "D32_FIELD_BINDINGS",
    "D32_FACT_ORDER",
    "Detail32ReviewRefused",
    "Detail32ReviewTask",
    "Detail32ReviewPack",
    "Detail32HumanDecision",
    "Detail32FieldBinding",
    "Detail32BindingResult",
    "build_detail32_observations",
    "detail32_admitted_observations",
    "build_detail32_review_pack",
    "write_detail32_review_pack",
    "record_detail32_review_decision",
    "bind_detail32_observations",
]

DETAIL32_REVIEW_SCHEMA = "steelspec-detail32-review-1"
DETAIL32_REVIEW_VERSION = "1.0.0"

DETAIL32_TASK_TYPE = "CONFIRM_DETAIL32_VISIBLE_FACT"
DETAIL32_ANSWER_TYPE = "CONFIRM_OR_REJECT"
DETAIL32_DECISION_CONFIRM = "CONFIRM"
DETAIL32_DECISION_REJECT = "REJECT"
DETAIL32_DECISIONS = (DETAIL32_DECISION_CONFIRM, DETAIL32_DECISION_REJECT)

DETAIL32_STATUS_AWAITING_REVIEW = "AWAITING_REVIEW"
DETAIL32_STATUS_BOUND = "BOUND"
DETAIL32_STATUS_REJECTED = "REJECTED"

DETAIL32_REFUSED_INVALID = "DETAIL32_REVIEW_REFUSED_INVALID"
DETAIL32_REFUSED_REVIEW_RECORD = "DETAIL32_REVIEW_REFUSED_REVIEW_RECORD"
DETAIL32_REFUSED_EVIDENCE = "DETAIL32_REVIEW_REFUSED_EVIDENCE"
DETAIL32_REFUSED_DECISION = "DETAIL32_REVIEW_REFUSED_DECISION"
DETAIL32_REFUSED_SOURCE_MISMATCH = "DETAIL32_REVIEW_REFUSED_SOURCE_MISMATCH"
DETAIL32_REFUSED_D32_PROMOTED = "DETAIL32_REVIEW_REFUSED_D32_PROMOTED"

#: What each visible fact supports in the EXISTING D32 component record.  The binding does
#: not infer these fields from the text; it names the fields the existing record already
#: sources from the same Detail 32/S102 annotation.
D32_FIELD_BINDINGS: dict[str, tuple[str, ...]] = {
    "150x80x6 CLEAT": (
        "outline_length_mm", "outline_width_mm", "outline_thickness_mm"),
    "2 - M20 8.8/S BOLTS": (
        "bolt_quantity", "bolt_size", "bolt_grade"),
    "200UB30": ("associated_members",),
    "200 PFC": ("associated_members",),
}

D32_FACT_ORDER: tuple[str, ...] = tuple(fact.token for fact in DETAIL_32_FACTS)

DETAIL32_SCOPE_STATEMENT = (
    "The review pack states what the real S401 page 12 Detail 32/S102 region visibly "
    "prints. It contains no human confirmation, no reviewer identity and no reviewer "
    "timestamp. The existing AI capture omitted the cleat dimensions; current_ai_value is "
    "None and is not evidence. Confirming a visible fact does not resolve hole diameter, "
    "hole coordinates, physical quantity, steel grade, weld evidence, structured approval "
    "or a fabrication mark, and D32 remains fabrication-refused."
)

DETAIL32_REQUIRED_CONFIRMATION = {
    "reviewer_identity": "an authenticated authorised reviewer's own id from the existing review record",
    "reviewer_role": "the reviewer role stated by the existing review authority",
    "confirmed_at": "the existing review record's recorded_at, ISO-8601 with a timezone",
    "review_reference": "the existing review/task/package reference the decision belongs to",
    "review_revision": "the existing review revision when the record carries one",
    "decision": "CONFIRM or REJECT for each visible fact",
    "evidence": "the reviewer's own statement that they inspected the original page and crop",
}


class Detail32ReviewRefused(ValueError):
    """A Detail 32 review operation was refused; `code` names the reason."""

    def __init__(self, code: str, detail: str) -> None:
        super().__init__(f"{code}: {detail}")
        self.code = code
        self.detail = detail


def _text(value: Any) -> str | None:
    if isinstance(value, str) and value.strip():
        return value
    return None


def _slug(token: str) -> str:
    return "".join(ch for ch in token.upper() if ch.isalnum())


def _field_name_for(token: str) -> str:
    return {
        "150x80x6 CLEAT": "cleat_outline",
        "2 - M20 8.8/S BOLTS": "bolt_callout",
        "200UB30": "associated_member_section_ub",
        "200 PFC": "associated_member_section_pfc",
    }[token]


def _field_family_for(token: str) -> str:
    if token == "150x80x6 CLEAT":
        return FIELD_FAMILY_PLATE
    if token == "2 - M20 8.8/S BOLTS":
        return FIELD_FAMILY_BOLT
    return FIELD_FAMILY_MEMBER_SECTION


def _fact_for_token(token: str) -> VisibleFact:
    for fact in DETAIL_32_FACTS:
        if fact.token == token:
            return fact
    raise Detail32ReviewRefused(
        DETAIL32_REFUSED_INVALID, f"{token!r} is not a Detail 32 visible fact.")


def _observation_source(fact: VisibleFact) -> ObservationSource:
    field_name = _field_name_for(fact.token)
    return ObservationSource(
        document_name=D32_DOCUMENT_NAME,
        page_count=D32_DOCUMENT_PAGE_COUNT,
        role=SOURCE_ROLE_DESIGN_STRUCTURAL,
        field_source=FieldSource(
            source_id=D32_SOURCE_ID,
            document_sha256=D32_DOCUMENT_SHA256,
            drawing_number=D32_DRAWING_NUMBER,
            page_number=D32_PAGE_NUMBER,
            revision=D32_REVISION,
            field=field_name,
            detail_reference=D32_DETAIL_REFERENCE,
            location="Detail 32/S102 reviewed region",
            interpretation=(
                f"The reviewed region visibly prints {fact.token!r}."),
            scope_limitation=(
                "A visible-fact observation only. It is not a human confirmation and it "
                "does not establish the missing D32 fabrication facts."),
        ),
        view_reference="DETAIL 32",
        region_reference=(
            f"Detail 32/S102 reviewed region {DETAIL_32_REGION.rectangle}"),
    )


def build_detail32_observations(
    source_bytes: bytes | bytearray,
    *,
    dpi: int = PAGE_RENDER_DPI,
) -> tuple[PageObservation, ...]:
    """The four UNCONFIRMED visible-fact observations, from the real Detail 32 region.

    The page and crop are rendered once and shared by all four observations.  Every
    observation is a VISUAL, RECORDED_SOURCE reading of the real page; none is an AI
    extraction and none is human-confirmed yet.
    """
    page_image, crop_image, _, _ = page_and_crop_image_evidence_with_bytes(
        source_bytes,
        DETAIL_32_REGION.page_number,
        DETAIL_32_REGION.rectangle,
        dpi=dpi,
        reference_prefix=f"{D32_SOURCE_ID}:{D32_PAGE_NUMBER}:detail_32",
        source_id=D32_SOURCE_ID,
    )
    observations: list[PageObservation] = []
    for index, fact in enumerate(DETAIL_32_FACTS, start=1):
        observations.append(PageObservation(
            schema=PAGE_OBSERVATION_SCHEMA,
            version=PAGE_OBSERVATION_VERSION,
            admission=None,
            observation_id=f"M1.56H2-D32-O{index:02d}-{_slug(fact.token)}",
            discipline=DISCIPLINE_STRUCTURAL,
            field_family=_field_family_for(fact.token),
            intended_use=INTENDED_USE_STRUCTURAL_DESIGN,
            field_name=_field_name_for(fact.token),
            observed_value=TypedObservationValue(VALUE_STRING, fact.token),
            observation_kind=OBSERVATION_KIND_VISUAL,
            extraction_method=EXTRACTION_RECORDED_SOURCE,
            extraction_version=(
                "M1.56H2 reviewed region detail_32; not an AI extraction"),
            source=_observation_source(fact),
            page_image=page_image,
            crop_image=crop_image,
            evidence_classification=CLASS_REQUIRES_ENGINEER_CONFIRMATION,
            review_status=REVIEW_REQUIRED,
            comparison_status=COMPARISON_NOT_COMPARED,
            conflict_status=CONFLICT_NONE,
            visual_observation=(
                f"The reviewed Detail 32/S102 region visibly states {fact.token!r}."),
            notes=(
                "Visible fact transcribed from the real S401 page 12 Detail 32/S102 "
                "region.",
                "The existing AI capture omitted the cleat dimensions; this observation "
                "does not claim an AI extraction.",
                "It is not human-confirmed until an authorised reviewer records a "
                "decision.",
                "It does not resolve hole diameter, confirmed hole coordinates, physical "
                "quantity, steel grade, weld evidence, structured approval or a "
                "fabrication mark.",
            ),
        ))
    return tuple(observations)


def detail32_admitted_observations(
    source_bytes: bytes | bytearray,
    *,
    dpi: int = PAGE_RENDER_DPI,
) -> tuple[PageObservation, ...]:
    """The four observations admitted against the registered structural source."""
    return tuple(
        admit_page_observation(observation)
        for observation in build_detail32_observations(source_bytes, dpi=dpi)
    )


@dataclasses.dataclass(frozen=True)
class Detail32ReviewTask:
    """One existing `ExceptionResolutionTask` plus the region/crop metadata it needs."""

    task: Any
    observation: PageObservation
    fact: VisibleFact
    d32_fields: tuple[str, ...]
    page_number: int
    rectangle: tuple[float, float, float, float]
    page_image: Mapping[str, Any]
    crop_image: Mapping[str, Any]

    def as_dict(self) -> dict[str, Any]:
        task_payload = dataclasses.asdict(self.task)
        return {
            "task": task_payload,
            "task_id": task_payload["task_id"],
            "task_type": task_payload["task_type"],
            "question": task_payload["question"],
            "allowed_choices": list(task_payload["allowed_choices"]),
            "status": task_payload["status"],
            "resolution": None,
            "observation_id": self.observation.observation_id,
            "visible_fact": self.fact.token,
            "d32_fields": list(self.d32_fields),
            "page_number": self.page_number,
            "rectangle": list(self.rectangle),
            "page_image": dict(self.page_image),
            "crop_image": dict(self.crop_image),
        }


def _make_task(
    index: int,
    observation: PageObservation,
    fact: VisibleFact,
) -> Detail32ReviewTask:
    # Lazy import: the existing task contract is reused, but importing the whole connection
    # review layer at module import is unnecessary for the page-evidence foundation.
    from app.cad_engine.exception_resolution import ExceptionResolutionTask, STATUS_OPEN

    task = ExceptionResolutionTask(
        task_id=f"M1.56H2-D32-T{index:02d}",
        task_type=DETAIL32_TASK_TYPE,
        blocker_codes=("D32_VISIBLE_FACT_AWAITING_HUMAN_REVIEW",),
        question=(
            f"On S401 page 12, Detail 32/S102, does the drawing visibly state "
            f"{fact.token!r}? Inspect the original page and the reviewed crop, then "
            "CONFIRM or REJECT this exact fact."
        ),
        current_ai_value=None,
        answer_type=DETAIL32_ANSWER_TYPE,
        allowed_choices=(DETAIL32_DECISION_CONFIRM, DETAIL32_DECISION_REJECT),
        evidence_requirement=(
            "Open the original S401 page 12 and the reviewed Detail 32/S102 crop. "
            "Confirm or reject the exact visible text. Do not infer missing fabrication "
            "facts."
        ),
        field_name=None,
        status=STATUS_OPEN,
        resolution=None,
    )
    return Detail32ReviewTask(
        task=task,
        observation=observation,
        fact=fact,
        d32_fields=D32_FIELD_BINDINGS[fact.token],
        page_number=DETAIL_32_REGION.page_number,
        rectangle=DETAIL_32_REGION.rectangle,
        page_image=observation.page_image.as_dict(),
        crop_image=observation.crop_image.as_dict(),
    )


@dataclasses.dataclass(frozen=True)
class Detail32ReviewPack:
    """The local, read-only review pack.  It never carries a human confirmation."""

    observations: tuple[PageObservation, ...]
    verifications: tuple[PageObservationVerification, ...]
    tasks: tuple[Detail32ReviewTask, ...]
    status: str = DETAIL32_STATUS_AWAITING_REVIEW
    artifacts: Mapping[str, str] | None = None
    human_confirmation: None = None

    def __post_init__(self) -> None:
        if self.status not in (
                DETAIL32_STATUS_AWAITING_REVIEW, DETAIL32_STATUS_BOUND,
                DETAIL32_STATUS_REJECTED):
            raise ValueError(f"unknown review-pack status {self.status!r}.")
        if self.human_confirmation is not None:
            raise ValueError(
                "a pre-review pack cannot carry a human confirmation; confirmation is "
                "recorded only through an existing review record.")
        if not self.observations or len(self.observations) != len(self.verifications) \
                or len(self.observations) != len(self.tasks):
            raise ValueError(
                "the pack needs one verification and one task for every observation.")

    def as_dict(self) -> dict[str, Any]:
        first = self.observations[0]
        return {
            "schema": DETAIL32_REVIEW_SCHEMA,
            "version": DETAIL32_REVIEW_VERSION,
            "status": self.status,
            "human_confirmation": None,
            "scope_statement": DETAIL32_SCOPE_STATEMENT,
            "source": {
                "source_id": D32_SOURCE_ID,
                "document_name": D32_DOCUMENT_NAME,
                "document_sha256": D32_DOCUMENT_SHA256,
                "page_count": D32_DOCUMENT_PAGE_COUNT,
            },
            "drawing": {
                "drawing_number": D32_DRAWING_NUMBER,
                "page_number": D32_PAGE_NUMBER,
                "revision": D32_REVISION,
                "detail_reference": D32_DETAIL_REFERENCE,
            },
            "region": {
                "label": DETAIL_32_REGION.label,
                "page_number": DETAIL_32_REGION.page_number,
                "rectangle": list(DETAIL_32_REGION.rectangle),
                "citation": DETAIL_32_REGION.citation,
                "visible_facts": [
                    {
                        "token": fact.token,
                        "citation": fact.citation,
                        "alternatives": list(fact.alternatives),
                    }
                    for fact in DETAIL_32_FACTS
                ],
            },
            "page_image": first.page_image.as_dict(),
            "crop_image": first.crop_image.as_dict(),
            "artifacts": dict(self.artifacts) if self.artifacts else None,
            "tasks": [task.as_dict() for task in self.tasks],
            "observations": [
                page_observation_dict(observation, verification=verification)
                for observation, verification in zip(self.observations, self.verifications)
            ],
            "required_confirmation": dict(DETAIL32_REQUIRED_CONFIRMATION),
        }


def build_detail32_review_pack(
    source_bytes: bytes | bytearray,
    *,
    dpi: int = PAGE_RENDER_DPI,
) -> Detail32ReviewPack:
    """Build the local review pack, verifying the real page/crop evidence first."""
    observations = detail32_admitted_observations(source_bytes, dpi=dpi)
    verifications = tuple(
        verify_page_observation(observation, source_bytes)
        for observation in observations
    )
    for verification in verifications:
        if verification.status != PAGE_VERIFICATION_AWAITING_REVIEW:
            raise Detail32ReviewRefused(
                DETAIL32_REFUSED_EVIDENCE,
                f"expected AWAITING_REVIEW, got {verification.status}: "
                f"{'; '.join(verification.reasons) or 'no reason stated'}.")
    tasks = tuple(
        _make_task(index, observation, fact)
        for index, (observation, fact) in enumerate(
            zip(observations, DETAIL_32_FACTS), start=1)
    )
    return Detail32ReviewPack(
        observations=observations,
        verifications=verifications,
        tasks=tasks,
    )


def write_detail32_review_pack(
    source_bytes: bytes | bytearray,
    output_dir: str | Path,
    *,
    dpi: int = PAGE_RENDER_DPI,
) -> dict[str, Path]:
    """Write the review pack and the REAL page/crop PNGs into `output_dir`.

    The caller owns the directory.  This writes local review artifacts only; it never
    uploads, stores or records anything in a database.
    """
    directory = Path(output_dir)
    directory.mkdir(parents=True, exist_ok=True)
    observations = detail32_admitted_observations(source_bytes, dpi=dpi)
    verifications = tuple(
        verify_page_observation(observation, source_bytes)
        for observation in observations
    )
    for verification in verifications:
        if verification.status != PAGE_VERIFICATION_AWAITING_REVIEW:
            raise Detail32ReviewRefused(
                DETAIL32_REFUSED_EVIDENCE,
                f"expected AWAITING_REVIEW, got {verification.status}: "
                f"{'; '.join(verification.reasons) or 'no reason stated'}.")
    page_image, crop_image, page_png, crop_png = page_and_crop_image_evidence_with_bytes(
        source_bytes,
        DETAIL_32_REGION.page_number,
        DETAIL_32_REGION.rectangle,
        dpi=dpi,
        reference_prefix=f"{D32_SOURCE_ID}:{D32_PAGE_NUMBER}:detail_32",
        source_id=D32_SOURCE_ID,
    )
    page_path = directory / "detail_32_page.png"
    crop_path = directory / "detail_32_crop.png"
    page_path.write_bytes(page_png)
    crop_path.write_bytes(crop_png)
    tasks = tuple(
        _make_task(index, observation, fact)
        for index, (observation, fact) in enumerate(
            zip(observations, DETAIL_32_FACTS), start=1)
    )
    pack = Detail32ReviewPack(
        observations=observations,
        verifications=verifications,
        tasks=tasks,
        artifacts={
            "page_image": page_path.name,
            "crop_image": crop_path.name,
        },
    )
    json_path = directory / "detail_32_review_task_pack.json"
    json_path.write_text(
        json.dumps(pack.as_dict(), indent=2, sort_keys=True) + "\n",
        encoding="utf-8")
    return {
        "review_pack": json_path,
        "page_image": page_path,
        "crop_image": crop_path,
    }


@dataclasses.dataclass(frozen=True)
class Detail32HumanDecision:
    """One human CONFIRM/REJECT, carrying the existing review record's confirmation."""

    task_id: str
    observation_id: str
    decision: str
    confirmation: ReviewerConfirmation

    def __post_init__(self) -> None:
        if _text(self.task_id) is None or _text(self.observation_id) is None:
            raise ValueError("task_id and observation_id must be non-empty strings.")
        if self.decision not in DETAIL32_DECISIONS:
            raise ValueError(
                f"decision must be one of {list(DETAIL32_DECISIONS)} "
                f"(got {self.decision!r}).")
        if not isinstance(self.confirmation, ReviewerConfirmation):
            raise ValueError("confirmation must be a ReviewerConfirmation.")

    def as_dict(self) -> dict[str, Any]:
        return {
            "task_id": self.task_id,
            "observation_id": self.observation_id,
            "decision": self.decision,
            "reviewer_confirmation": self.confirmation.as_dict(),
        }


def record_detail32_review_decision(
    task_id: str,
    observation_id: str,
    decision: str,
    review_record: Mapping[str, Any],
    *,
    reviewer_role: str,
    review_reference: str,
) -> Detail32HumanDecision:
    """Record a decision ONLY from an existing review record's own human fields.

    `review_record` must be the existing record carrying `reviewer`, `recorded_at` and
    (optionally) `review_revision`.  Nothing is invented: a missing reviewer or timestamp
    is refused, and a naive timestamp is refused by `ReviewerConfirmation`.
    """
    if decision not in DETAIL32_DECISIONS:
        raise Detail32ReviewRefused(
            DETAIL32_REFUSED_DECISION,
            f"decision must be one of {list(DETAIL32_DECISIONS)} (got {decision!r}).")
    try:
        confirmation = ReviewerConfirmation.from_review_record(
            review_record,
            reviewer_role=reviewer_role,
            review_reference=review_reference,
        )
    except (TypeError, ValueError) as error:
        raise Detail32ReviewRefused(
            DETAIL32_REFUSED_REVIEW_RECORD, str(error)) from error
    return Detail32HumanDecision(
        task_id=task_id,
        observation_id=observation_id,
        decision=decision,
        confirmation=confirmation,
    )


@dataclasses.dataclass(frozen=True)
class Detail32FieldBinding:
    """One confirmed observation bound to the existing D32 FieldSource(s)."""

    observation_id: str
    fact: str
    d32_fields: tuple[str, ...]
    d32_field_sources: tuple[FieldSource, ...]
    confirmation: ReviewerConfirmation
    observation_fingerprint: str
    page_image_sha256: str
    crop_image_sha256: str
    status: str = DETAIL32_STATUS_BOUND

    def __post_init__(self) -> None:
        if _text(self.observation_id) is None or _text(self.fact) is None:
            raise ValueError("observation_id and fact must be non-empty strings.")
        if not self.d32_fields or len(self.d32_fields) != len(self.d32_field_sources):
            raise ValueError(
                "the binding needs one existing D32 FieldSource for every named field.")
        if any(not isinstance(source, FieldSource)
               for source in self.d32_field_sources):
            raise ValueError("every d32_field_source must be a FieldSource.")
        if tuple(source.field for source in self.d32_field_sources) != self.d32_fields:
            raise ValueError(
                "the bound D32 FieldSources do not state the named fields.")
        if not isinstance(self.confirmation, ReviewerConfirmation):
            raise ValueError("confirmation must be a ReviewerConfirmation.")
        if self.status != DETAIL32_STATUS_BOUND:
            raise ValueError(f"a field binding must have status {DETAIL32_STATUS_BOUND!r}.")

    def as_dict(self) -> dict[str, Any]:
        return {
            "observation_id": self.observation_id,
            "fact": self.fact,
            "d32_fields": list(self.d32_fields),
            "d32_field_sources": [
                source.as_dict() for source in self.d32_field_sources],
            "reviewer_confirmation": self.confirmation.as_dict(),
            "observation_fingerprint": self.observation_fingerprint,
            "page_image_sha256": self.page_image_sha256,
            "crop_image_sha256": self.crop_image_sha256,
            "status": self.status,
        }


@dataclasses.dataclass(frozen=True)
class Detail32BindingResult:
    """The outcome of trying to bind a review decision set to the D32 FieldSources."""

    status: str
    bindings: tuple[Detail32FieldBinding, ...] = ()
    verifications: tuple[PageObservationVerification, ...] = ()
    rejected_task_ids: tuple[str, ...] = ()
    reasons: tuple[str, ...] = ()
    d32_fabrication_status: str | None = None

    def __post_init__(self) -> None:
        if self.status not in (
                DETAIL32_STATUS_AWAITING_REVIEW, DETAIL32_STATUS_BOUND,
                DETAIL32_STATUS_REJECTED):
            raise ValueError(f"unknown binding status {self.status!r}.")
        if self.status == DETAIL32_STATUS_BOUND and not self.bindings:
            raise ValueError("a BOUND result must carry at least one binding.")
        if self.status != DETAIL32_STATUS_BOUND and self.bindings:
            raise ValueError("only a BOUND result may carry bindings.")

    def as_dict(self) -> dict[str, Any]:
        return {
            "status": self.status,
            "bindings": [binding.as_dict() for binding in self.bindings],
            "verifications": [
                verification.as_dict() for verification in self.verifications],
            "rejected_task_ids": list(self.rejected_task_ids),
            "reasons": list(self.reasons),
            "d32_fabrication_status": self.d32_fabrication_status,
        }


def _d32_field_sources(
    d32_record: Any,
    fields: Sequence[str],
) -> tuple[FieldSource, ...]:
    sources: list[FieldSource] = []
    for field_name in fields:
        evidence = getattr(d32_record, field_name, None)
        source = getattr(evidence, "source", None)
        if not isinstance(source, FieldSource):
            raise Detail32ReviewRefused(
                DETAIL32_REFUSED_SOURCE_MISMATCH,
                f"the existing D32 field {field_name!r} has no FieldSource.")
        sources.append(source)
    return tuple(sources)


def bind_detail32_observations(
    observations: Sequence[PageObservation],
    decisions: Sequence[Detail32HumanDecision],
    source_bytes: bytes | bytearray,
    *,
    d32_record: Any | None = None,
) -> Detail32BindingResult:
    """Bind a COMPLETE confirmed decision set to the existing D32 FieldSources.

    Fail-closed: a missing decision leaves the whole set AWAITING_REVIEW; a REJECT leaves
    it REJECTED; a confirmation that does not re-verify operationally is refused.  On
    success the D32 component record is NOT mutated and Gate D is re-checked to remain
    REFUSED.
    """
    if not observations:
        raise Detail32ReviewRefused(
            DETAIL32_REFUSED_INVALID, "no observations were supplied.")
    by_observation = {decision.observation_id: decision for decision in decisions}
    if len(by_observation) != len(decisions):
        raise Detail32ReviewRefused(
            DETAIL32_REFUSED_DECISION, "two decisions name the same observation.")
    known = {observation.observation_id for observation in observations}
    unknown = set(by_observation) - known
    if unknown:
        raise Detail32ReviewRefused(
            DETAIL32_REFUSED_DECISION,
            f"decisions name unknown observations: {sorted(unknown)}.")
    missing = sorted(known - set(by_observation))
    if missing:
        return Detail32BindingResult(
            status=DETAIL32_STATUS_AWAITING_REVIEW,
            reasons=tuple(
                f"no human decision is recorded for observation {observation_id!r}; "
                "the pack remains awaiting review." for observation_id in missing),
        )
    rejected = tuple(
        decision.task_id for decision in decisions
        if decision.decision == DETAIL32_DECISION_REJECT)
    if rejected:
        return Detail32BindingResult(
            status=DETAIL32_STATUS_REJECTED,
            rejected_task_ids=rejected,
            reasons=(
                "at least one visible fact was rejected; no partial binding is made.",
            ),
        )

    record = d32_record if d32_record is not None else d32_evidence()
    fabrication = assess_fabrication_ready(record)
    if fabrication.status != GATE_D_FABRICATION_REFUSED:
        raise Detail32ReviewRefused(
            DETAIL32_REFUSED_D32_PROMOTED,
            "the existing D32 component record is no longer fabrication-refused; the "
            "binding refuses to run against a promoted record.")

    bindings: list[Detail32FieldBinding] = []
    verifications: list[PageObservationVerification] = []
    for index, observation in enumerate(observations, start=1):
        if isinstance(observation.admission, SyntheticFixtureAdmission):
            raise Detail32ReviewRefused(
                DETAIL32_REFUSED_EVIDENCE,
                f"observation {observation.observation_id!r} is SYNTHETIC; a synthetic "
                "fixture can never be bound as structural evidence.")
        if not isinstance(observation.admission, PageObservationAdmission):
            raise Detail32ReviewRefused(
                DETAIL32_REFUSED_EVIDENCE,
                f"observation {observation.observation_id!r} has no operational source "
                "admission; a bare observation is not bindable evidence.")
        decision = by_observation[observation.observation_id]
        expected_task_id = f"M1.56H2-D32-T{index:02d}"
        if decision.task_id != expected_task_id:
            raise Detail32ReviewRefused(
                DETAIL32_REFUSED_DECISION,
                f"observation {observation.observation_id!r} expects task "
                f"{expected_task_id!r}, not {decision.task_id!r}.")
        if decision.decision != DETAIL32_DECISION_CONFIRM:
            raise Detail32ReviewRefused(
                DETAIL32_REFUSED_DECISION,
                f"observation {observation.observation_id!r} is not CONFIRM.")
        fact_token = str(observation.observed_value.value)
        fields = D32_FIELD_BINDINGS.get(fact_token)
        if fields is None:
            raise Detail32ReviewRefused(
                DETAIL32_REFUSED_INVALID,
                f"{fact_token!r} has no existing D32 field binding.")
        confirmed = dataclasses.replace(
            observation,
            admission=None,
            review_status=REVIEW_HUMAN_CONFIRMED,
            reviewer_confirmation=decision.confirmation,
        )
        try:
            admitted = admit_page_observation(confirmed)
            verification = require_operational_page_observation(
                admitted, source_bytes)
        except PageObservationRefused as error:
            raise Detail32ReviewRefused(
                DETAIL32_REFUSED_EVIDENCE,
                f"observation {observation.observation_id!r} did not re-verify: "
                f"{error.code}: {error.detail}") from error
        verifications.append(verification)
        sources = _d32_field_sources(record, fields)
        observation_source = observation.source.field_source
        for source in sources:
            if (source.source_id, source.document_sha256,
                    source.drawing_number, source.page_number,
                    source.revision, source.detail_reference) != (
                    observation_source.source_id, observation_source.document_sha256,
                    observation_source.drawing_number, observation_source.page_number,
                    observation_source.revision,
                    observation_source.detail_reference):
                raise Detail32ReviewRefused(
                    DETAIL32_REFUSED_SOURCE_MISMATCH,
                    f"the confirmed observation {observation.observation_id!r} and the "
                    f"existing D32 field {source.field!r} do not share the same source "
                    "identity.")
        bindings.append(Detail32FieldBinding(
            observation_id=observation.observation_id,
            fact=fact_token,
            d32_fields=tuple(fields),
            d32_field_sources=sources,
            confirmation=decision.confirmation,
            observation_fingerprint=observation_fingerprint(admitted),
            page_image_sha256=admitted.page_image.sha256,
            crop_image_sha256=admitted.crop_image.sha256,
        ))
    if assess_fabrication_ready(record).status != GATE_D_FABRICATION_REFUSED:
        raise Detail32ReviewRefused(
            DETAIL32_REFUSED_D32_PROMOTED,
            "the D32 component record changed to fabrication-ready during the binding.")
    return Detail32BindingResult(
        status=DETAIL32_STATUS_BOUND,
        bindings=tuple(bindings),
        verifications=tuple(verifications),
        d32_fabrication_status=fabrication.status,
    )
