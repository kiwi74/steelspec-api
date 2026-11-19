"""M35 — evidence-backed geometry primitives.

Every geometric value SteelSpec reconstructs must answer five questions:

    WHAT    is the canonical entity and field?
    VALUE   what value (if any) is admitted?
    STATUS  is it FACT, DERIVED, INFERENCE, UNRESOLVED, NOT_ESTABLISHED,
            CONFLICTED or ENGINEERING_APPROVAL_REQUIRED?
    SOURCE  which admitted design document, drawing, revision, page, detail and
            annotation does it come from?
    WHY     if it is not established, what exactly is missing or conflicted?

This module is the single vocabulary for those answers.  It is pure: no file,
PDF, database or drawing I/O.  It deliberately refuses to construct a decided
geometry field without provenance, and it refuses to turn a missing value into
zero, a default or an inferred value.

HARD RULES
==========
1. ``FACT`` requires an admitted ``GeometrySource``.  A bare number is not evidence.
2. ``DERIVED`` requires a source and an auditable calculation.  A derivation is
   only accepted when the inputs and arithmetic are recorded.
3. ``CONFLICTED`` may retain the recorded value for review but is never
   ``established``; it must name the conflict and the resolution authority.
4. ``NOT_ESTABLISHED`` carries no value.  It must state why the field is missing.
5. ``INFERENCE`` is context, never manufacturing geometry.
6. Only ``FACT`` and ``DERIVED`` are decided.  Only decided geometry may be
   presented as established geometry.  Nothing in this module makes a drawing
   fabrication-ready.
"""
from __future__ import annotations

import dataclasses
import math
from typing import Any, Iterable, Mapping, Sequence

from app.cad_engine.field_evidence_status import (
    CONFLICTED,
    DECIDED_STATUSES,
    DERIVED,
    ENGINEERING_APPROVAL_REQUIRED,
    FACT,
    INFERENCE,
    NOT_ESTABLISHED,
    STATUSES,
    UNRESOLVED,
    validate_status,
)
from app.cad_engine.evidence_vocabulary import (
    OBSERVED,
    Assumption,
    ConfirmationRecord,
    ConfirmationRefused,
    EvidenceDisposition,
    confirmation_values_match,
    is_valid_assumption,
    is_valid_confirmation,
    legacy_to_user_facing,
)

__all__ = [
    "GeometryRefused",
    "GeometrySource",
    "GeometryField",
    "CoordinateFrame",
    "fact_field",
    "observed_field",
    "derived_field",
    "inference_field",
    "unresolved_field",
    "not_established_field",
    "conflicted_field",
    "engineering_approval_required_field",
    "confirmed_field",
    "assumed_field",
    "dimension_chain_total",
    "transform_point",
    "transform_points",
    "new_issue_id",
]


class GeometryRefused(ValueError):
    """Raised when a geometry value would be asserted without admitted evidence."""

    def __init__(self, code: str, detail: str) -> None:
        self.code = code
        self.detail = detail
        super().__init__(f"{code}: {detail}")


def _text(value: Any) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def _finite_number(value: Any) -> bool:
    return (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and math.isfinite(float(value)))


def _point(value: Any) -> tuple[float, float] | None:
    if not isinstance(value, (list, tuple)) or len(value) != 2:
        return None
    if not all(_finite_number(item) for item in value):
        return None
    return (float(value[0]), float(value[1]))


@dataclasses.dataclass(frozen=True)
class GeometrySource:
    """One admitted design-evidence address for a geometry field."""

    source_id: str
    file_name: str
    role: str
    drawing_number: str | None = None
    revision: str | None = None
    page_number: int | None = None
    detail_reference: str | None = None
    annotation_reference: str | None = None
    bbox: tuple[float, float, float, float] | None = None
    document_sha256: str | None = None
    interpretation: str | None = None
    scope_limitation: str | None = None

    def __post_init__(self) -> None:
        if not _text(self.source_id):
            raise GeometryRefused("SOURCE_ID_MISSING", "a source id is required")
        if not _text(self.file_name):
            raise GeometryRefused(
                "SOURCE_FILE_MISSING", "the original drawing filename is required")
        if not _text(self.role):
            raise GeometryRefused("SOURCE_ROLE_MISSING", "a source role is required")
        if self.page_number is not None and (
                not isinstance(self.page_number, int) or self.page_number < 1):
            raise GeometryRefused(
                "SOURCE_PAGE_INVALID", "page_number must be a positive integer")
        if self.bbox is not None and (
                not isinstance(self.bbox, (list, tuple)) or len(self.bbox) != 4
                or not all(_finite_number(item) for item in self.bbox)):
            raise GeometryRefused(
                "SOURCE_BBOX_INVALID", "bbox must be four finite numbers")

    @property
    def citation(self) -> str:
        parts = [self.file_name]
        if self.drawing_number:
            parts.append(str(self.drawing_number))
        if self.page_number is not None:
            parts.append(f"page {self.page_number}")
        if self.revision:
            parts.append(f"rev {self.revision}")
        if self.detail_reference:
            parts.append(f"detail {self.detail_reference}")
        if self.annotation_reference:
            parts.append(f"annotation {self.annotation_reference}")
        return " ".join(parts)

    def as_dict(self) -> dict[str, Any]:
        return {
            "source_id": self.source_id,
            "file_name": self.file_name,
            "role": self.role,
            "drawing_number": self.drawing_number,
            "revision": self.revision,
            "page_number": self.page_number,
            "detail_reference": self.detail_reference,
            "annotation_reference": self.annotation_reference,
            "bbox": list(self.bbox) if self.bbox is not None else None,
            "document_sha256": self.document_sha256,
            "interpretation": self.interpretation,
            "scope_limitation": self.scope_limitation,
            "citation": self.citation,
        }


@dataclasses.dataclass(frozen=True)
class GeometryField:
    """A single geometry field with its canonical status and provenance."""

    entity_type: str
    entity_id: str
    field: str
    value: Any
    status: str
    unit: str | None = None
    source: GeometrySource | None = None
    calculation: str | None = None
    conflict_id: str | None = None
    reason: str | None = None
    coordinates: tuple[float, float] | None = None
    evidence_status: str | None = None
    candidates: tuple[Any, ...] = ()
    #: M2.0 — a named-person confirmation.  Optional and additive: a legacy
    #: ``FACT`` without one remains source-supported (OBSERVED), never
    #: automatically CONFIRMED.
    confirmation: ConfirmationRecord | None = None
    #: M2.0 — the rule-backed assumption, when the field is an assumption.
    #: The assumption itself enforces rule ID, citation and visible flag.
    assumption: Assumption | None = None
    #: M2.0 — the project identity.  Optional for fields without a confirmation;
    #: when a valid confirmation is attached, this is required and must match the
    #: confirmation's ``project_id``.  Omission therefore fails closed for a
    #: confirmed field rather than acting as a wildcard.
    project_id: str | None = None

    def __post_init__(self) -> None:
        if not _text(self.entity_type):
            raise GeometryRefused("ENTITY_TYPE_MISSING", "entity_type is required")
        if not _text(self.entity_id):
            raise GeometryRefused("ENTITY_ID_MISSING", "entity_id is required")
        if not _text(self.field):
            raise GeometryRefused("FIELD_NAME_MISSING", "field is required")
        validate_status(self.status)
        if self.coordinates is not None and _point(self.coordinates) is None:
            raise GeometryRefused(
                "COORDINATES_INVALID", "coordinates must be two finite numbers")

        if self.status == FACT:
            if self.value is None:
                raise GeometryRefused(
                    "FACT_WITHOUT_VALUE",
                    f"{self.entity_id}.{self.field} cannot be FACT with no value")
            if self.source is None:
                raise GeometryRefused(
                    "FACT_WITHOUT_SOURCE",
                    f"{self.entity_id}.{self.field} cannot be FACT without an "
                    "admitted design source")
        elif self.status == DERIVED:
            if self.value is None:
                raise GeometryRefused(
                    "DERIVED_WITHOUT_VALUE",
                    f"{self.entity_id}.{self.field} cannot be DERIVED with no value")
            if self.source is None:
                raise GeometryRefused(
                    "DERIVED_WITHOUT_SOURCE",
                    f"{self.entity_id}.{self.field} cannot be DERIVED without an "
                    "admitted design source")
            if not _text(self.calculation):
                raise GeometryRefused(
                    "DERIVED_WITHOUT_CALCULATION",
                    f"{self.entity_id}.{self.field} must record its derivation")
        elif self.status == CONFLICTED:
            if not _text(self.conflict_id):
                raise GeometryRefused(
                    "CONFLICT_WITHOUT_ID",
                    f"{self.entity_id}.{self.field} must name its conflict")
            if not _text(self.reason):
                raise GeometryRefused(
                    "CONFLICT_WITHOUT_REASON",
                    f"{self.entity_id}.{self.field} must state why it is conflicted")
        elif self.status == NOT_ESTABLISHED:
            if self.value is not None:
                raise GeometryRefused(
                    "NOT_ESTABLISHED_WITH_VALUE",
                    f"{self.entity_id}.{self.field} is NOT_ESTABLISHED and cannot "
                    "carry a value")
            if not _text(self.reason):
                raise GeometryRefused(
                    "NOT_ESTABLISHED_WITHOUT_REASON",
                    f"{self.entity_id}.{self.field} must state why it is missing")
        elif self.status in (UNRESOLVED, INFERENCE, ENGINEERING_APPROVAL_REQUIRED):
            if not _text(self.reason):
                raise GeometryRefused(
                    f"{self.status}_WITHOUT_REASON",
                    f"{self.entity_id}.{self.field} must state its limitation")

        # A confirmation slot holds a ConfirmationRecord and nothing else: another
        # record type with a ``valid`` attribute is a different kind of authority.
        if (self.confirmation is not None
                and not isinstance(self.confirmation, ConfirmationRecord)):
            raise ConfirmationRefused(
                "CONFIRMATION_NOT_A_RECORD",
                f"{self.entity_id}.{self.field}: a confirmation must be a "
                f"ConfirmationRecord, not {type(self.confirmation).__name__}.")

        # M2.0.1 — a valid confirmation is bound to exactly one project, entity,
        # field and value.  This check lives in __post_init__ so direct
        # construction, dataclasses.replace() and with_confirmation() all fail
        # closed.  An invalid confirmation is retained only so the field can
        # report UNRESOLVED; it never reports CONFIRMED.
        if is_valid_confirmation(self.confirmation):
            if not _text(self.project_id):
                raise ConfirmationRefused(
                    "CONFIRMATION_PROJECT_REQUIRED",
                    f"{self.entity_id}.{self.field} needs a project_id to hold "
                    "a confirmation.")
            if self.project_id != self.confirmation.project_id:
                raise ConfirmationRefused(
                    "CONFIRMATION_PROJECT_MISMATCH",
                    f"confirmation is for project "
                    f"{self.confirmation.project_id!r}, not {self.project_id!r}.")
            if self.entity_id != self.confirmation.entity_id:
                raise ConfirmationRefused(
                    "CONFIRMATION_ENTITY_MISMATCH",
                    f"confirmation is for entity "
                    f"{self.confirmation.entity_id!r}, not {self.entity_id!r}.")
            if self.confirmation.field != self.field:
                raise ConfirmationRefused(
                    "CONFIRMATION_FIELD_MISMATCH",
                    f"confirmation is for {self.confirmation.field!r}, not "
                    f"{self.field!r}.")
            if not confirmation_values_match(
                    self.confirmation.value, self.value):
                raise ConfirmationRefused(
                    "CONFIRMATION_VALUE_MISMATCH",
                    f"confirmation value {self.confirmation.value!r} does not "
                    f"match {self.value!r}.")

    @property
    def established(self) -> bool:
        """True only for FACT/DERIVED with an admitted value."""
        return self.status in DECIDED_STATUSES and self.value is not None

    @property
    def manufacturing(self) -> bool:
        """Only established geometry may be presented as manufacturing geometry."""
        return self.established

    @property
    def is_missing(self) -> bool:
        return self.status in (UNRESOLVED, NOT_ESTABLISHED)

    @property
    def confirmation_disposition(self) -> EvidenceDisposition:
        """The five-status M2.0 view of this field, without changing ``status``."""
        return legacy_to_user_facing(
            self.status,
            source_present=self.source is not None,
            value_present=self.value is not None,
            confirmation=self.confirmation,
            assumption=self.assumption,
            calculation_present=(
                bool(self.calculation) if self.status == DERIVED else None),
            reason=self.reason,
            conflict_id=self.conflict_id,
        )

    @property
    def user_facing_status(self) -> str:
        """OBSERVED/DERIVED/ASSUMED/UNRESOLVED/CONFIRMED for presentation."""
        return self.confirmation_disposition.status

    @property
    def confirmed(self) -> bool:
        """True only for a legacy FACT with a valid named-person confirmation."""
        return (self.status == FACT
                and is_valid_confirmation(self.confirmation))

    @property
    def observed(self) -> bool:
        """True only when the five-status view is ``OBSERVED``.

        A FACT carrying an invalid confirmation is not silently downgraded to
        ``OBSERVED``; its user-facing status is ``UNRESOLVED``.
        """
        return self.user_facing_status == OBSERVED

    def with_coordinates(
        self, coordinates: tuple[float, float],
    ) -> "GeometryField":
        return dataclasses.replace(self, coordinates=coordinates)

    def with_confirmation(
        self, confirmation: ConfirmationRecord,
    ) -> "GeometryField":
        """Attach a confirmation without changing the legacy status."""
        return dataclasses.replace(self, confirmation=confirmation)

    def with_assumption(self, assumption: Assumption) -> "GeometryField":
        return dataclasses.replace(self, assumption=assumption)

    def as_dict(self) -> dict[str, Any]:
        def _value(value: Any) -> Any:
            if isinstance(value, tuple):
                return [_value(item) for item in value]
            return value

        return {
            "entity_type": self.entity_type,
            "entity_id": self.entity_id,
            "field": self.field,
            "value": _value(self.value),
            "unit": self.unit,
            "status": self.status,
            "established": self.established,
            "manufacturing": self.manufacturing,
            "source": self.source.as_dict() if self.source else None,
            "calculation": self.calculation,
            "conflict_id": self.conflict_id,
            "reason": self.reason,
            "coordinates": (
                list(self.coordinates) if self.coordinates is not None else None),
            "evidence_status": self.evidence_status,
            "candidates": [_value(item) for item in self.candidates],
            "project_id": self.project_id,
            "confirmation": (
                self.confirmation.as_mapping()
                if self.confirmation is not None else None),
            "assumption": (
                self.assumption.as_mapping()
                if self.assumption is not None else None),
            "user_facing_status": self.user_facing_status,
            "confirmed": self.confirmed,
        }


def fact_field(
    entity_type: str, entity_id: str, field: str, value: Any, *,
    source: GeometrySource, unit: str | None = None,
    calculation: str | None = None,
    coordinates: tuple[float, float] | None = None,
    evidence_status: str | None = None,
    confirmation: ConfirmationRecord | None = None,
    assumption: Assumption | None = None,
    project_id: str | None = None,
) -> GeometryField:
    """A printed/admitted value.  A source is mandatory.

    This remains the legacy source-supported constructor.  Its user-facing
    status is ``OBSERVED`` unless a valid ``confirmation`` is supplied; it is
    never automatically ``CONFIRMED``.  A valid confirmation must match the
    field, value, project and entity exactly.
    """
    if is_valid_confirmation(confirmation):
        if confirmation.field != field:
            raise ConfirmationRefused(
                "CONFIRMATION_FIELD_MISMATCH",
                f"confirmation is for {confirmation.field!r}, not {field!r}.")
        if not confirmation_values_match(confirmation.value, value):
            raise ConfirmationRefused(
                "CONFIRMATION_VALUE_MISMATCH",
                "the confirmation value does not match the field value.")
    return GeometryField(
        entity_type=entity_type, entity_id=entity_id, field=field, value=value,
        status=FACT, unit=unit, source=source, calculation=calculation,
        coordinates=coordinates, evidence_status=evidence_status,
        confirmation=confirmation, assumption=assumption, project_id=project_id)


def observed_field(
    entity_type: str, entity_id: str, field: str, value: Any, *,
    source: GeometrySource, unit: str | None = None,
    coordinates: tuple[float, float] | None = None,
    evidence_status: str | None = None,
    assumption: Assumption | None = None,
    project_id: str | None = None,
) -> GeometryField:
    """A source-supported observation.  It is not confirmed."""
    return fact_field(
        entity_type, entity_id, field, value, source=source, unit=unit,
        coordinates=coordinates, evidence_status=evidence_status,
        assumption=assumption, project_id=project_id)


def confirmed_field(
    entity_type: str, entity_id: str, field: str, value: Any, *,
    source: GeometrySource, confirmation: ConfirmationRecord,
    unit: str | None = None,
    coordinates: tuple[float, float] | None = None,
    evidence_status: str | None = None,
    project_id: str | None = None,
) -> GeometryField:
    """A source-supported value with a valid named-person confirmation."""
    confirmation.assert_valid()
    if confirmation.field != field:
        raise ConfirmationRefused(
            "CONFIRMATION_FIELD_MISMATCH",
            f"confirmation is for {confirmation.field!r}, not {field!r}.")
    if not confirmation_values_match(confirmation.value, value):
        raise ConfirmationRefused(
            "CONFIRMATION_VALUE_MISMATCH",
            "the confirmation value does not match the field value.")
    return fact_field(
        entity_type, entity_id, field, value, source=source, unit=unit,
        coordinates=coordinates, evidence_status=evidence_status,
        confirmation=confirmation, project_id=project_id)


def assumed_field(
    entity_type: str, entity_id: str, field: str, value: Any, *,
    assumption: Assumption, source: GeometrySource | None = None,
    unit: str | None = None,
    coordinates: tuple[float, float] | None = None,
    project_id: str | None = None,
) -> GeometryField:
    """A rule-backed assumption, carrying its rule ID, citation and flag."""
    if not is_valid_assumption(assumption):
        raise GeometryRefused(
            "ASSUMPTION_INCOMPLETE",
            "an assumption needs a rule ID, source citation and drawing flag")
    return GeometryField(
        entity_type=entity_type, entity_id=entity_id, field=field, value=value,
        status=INFERENCE, unit=unit, source=source,
        coordinates=coordinates, assumption=assumption, project_id=project_id,
        reason="RULE_BACKED_ASSUMPTION_REQUIRES_APPROVAL")


def derived_field(
    entity_type: str, entity_id: str, field: str, value: Any, *,
    source: GeometrySource, calculation: str, unit: str | None = None,
    coordinates: tuple[float, float] | None = None,
    evidence_status: str | None = None,
) -> GeometryField:
    """A value calculated from admitted inputs.  The calculation is mandatory."""
    return GeometryField(
        entity_type=entity_type, entity_id=entity_id, field=field, value=value,
        status=DERIVED, unit=unit, source=source, calculation=calculation,
        coordinates=coordinates, evidence_status=evidence_status)


def inference_field(
    entity_type: str, entity_id: str, field: str, value: Any, *,
    reason: str, source: GeometrySource | None = None,
    unit: str | None = None,
    assumption: Assumption | None = None,
) -> GeometryField:
    return GeometryField(
        entity_type=entity_type, entity_id=entity_id, field=field, value=value,
        status=INFERENCE, unit=unit, source=source, reason=reason,
        assumption=assumption)


def unresolved_field(
    entity_type: str, entity_id: str, field: str, value: Any, *,
    reason: str, source: GeometrySource | None = None,
    unit: str | None = None,
    evidence_status: str | None = None,
    candidates: Sequence[Any] = (),
) -> GeometryField:
    """An observation that exists but is not admitted.  It is not established."""
    return GeometryField(
        entity_type=entity_type, entity_id=entity_id, field=field, value=value,
        status=UNRESOLVED, unit=unit, source=source, reason=reason,
        evidence_status=evidence_status,
        candidates=tuple(candidates))


def not_established_field(
    entity_type: str, entity_id: str, field: str, *, reason: str,
    unit: str | None = None,
) -> GeometryField:
    return GeometryField(
        entity_type=entity_type, entity_id=entity_id, field=field, value=None,
        status=NOT_ESTABLISHED, unit=unit, reason=reason)


def conflicted_field(
    entity_type: str, entity_id: str, field: str, *,
    conflict_id: str, reason: str, recorded_value: Any = None,
    source: GeometrySource | None = None, unit: str | None = None,
    evidence_status: str | None = None,
) -> GeometryField:
    """A field with competing evidence.  The recorded value is never admitted."""
    return GeometryField(
        entity_type=entity_type, entity_id=entity_id, field=field,
        value=recorded_value, status=CONFLICTED, unit=unit, source=source,
        conflict_id=conflict_id, reason=reason, evidence_status=evidence_status)


def engineering_approval_required_field(
    entity_type: str, entity_id: str, field: str, *, reason: str,
    value: Any = None,
) -> GeometryField:
    return GeometryField(
        entity_type=entity_type, entity_id=entity_id, field=field, value=value,
        status=ENGINEERING_APPROVAL_REQUIRED, reason=reason)


@dataclasses.dataclass(frozen=True)
class CoordinateFrame:
    """An explicit coordinate frame.

    A component's hole coordinates are only meaningful relative to a frame.  A
    frame is itself evidence: if no origin/rotation is printed, the frame must
    stay at the drawing-local default and no global position is claimed.
    """

    origin: tuple[float, float] = (0.0, 0.0)
    rotation_deg: float = 0.0
    mirrored: bool = False
    description: str = ""

    def __post_init__(self) -> None:
        if _point(self.origin) is None:
            raise GeometryRefused(
                "FRAME_ORIGIN_INVALID", "frame origin must be two finite numbers")
        if not _finite_number(self.rotation_deg):
            raise GeometryRefused(
                "FRAME_ROTATION_INVALID", "frame rotation must be finite")

    def to_local(self, point: Sequence[float]) -> tuple[float, float]:
        p = _point(point)
        if p is None:
            raise GeometryRefused(
                "POINT_INVALID", "point must be two finite numbers")
        x = p[0] - self.origin[0]
        y = p[1] - self.origin[1]
        radians = math.radians(-self.rotation_deg)
        cos, sin = math.cos(radians), math.sin(radians)
        rx = x * cos - y * sin
        ry = x * sin + y * cos
        if self.mirrored:
            rx = -rx
        return (_clean(rx), _clean(ry))

    def to_global(self, point: Sequence[float]) -> tuple[float, float]:
        p = _point(point)
        if p is None:
            raise GeometryRefused(
                "POINT_INVALID", "point must be two finite numbers")
        x = -p[0] if self.mirrored else p[0]
        y = p[1]
        radians = math.radians(self.rotation_deg)
        cos, sin = math.cos(radians), math.sin(radians)
        gx = x * cos - y * sin + self.origin[0]
        gy = x * sin + y * cos + self.origin[1]
        return (_clean(gx), _clean(gy))

    def as_dict(self) -> dict[str, Any]:
        return {
            "origin": list(self.origin),
            "rotation_deg": self.rotation_deg,
            "mirrored": self.mirrored,
            "description": self.description,
        }


def _clean(value: float) -> float:
    """Remove floating-point noise without changing the geometry."""
    rounded = round(float(value), 9)
    return 0.0 if rounded == 0 else rounded


def transform_point(
    point: Sequence[float], frame: CoordinateFrame,
) -> tuple[float, float]:
    """Transform a local point into the global frame."""
    return frame.to_global(point)


def transform_points(
    points: Iterable[Sequence[float]], frame: CoordinateFrame,
) -> tuple[tuple[float, float], ...]:
    return tuple(frame.to_global(point) for point in points)


def dimension_chain_total(
    segments: Iterable[Any], *, field: str | None = None,
) -> tuple[float, str]:
    """Sum a printed dimension chain and return the total plus its calculation.

    Every segment must be a positive finite number.  The returned calculation is
    stored verbatim on the derived field, so the total is auditable.
    """
    values: list[float] = []
    for segment in segments:
        if not _finite_number(segment):
            raise GeometryRefused(
                "CHAIN_SEGMENT_INVALID",
                f"dimension chain segment must be a finite number: {segment!r}")
        value = float(segment)
        if value <= 0:
            raise GeometryRefused(
                "CHAIN_SEGMENT_NOT_POSITIVE",
                f"dimension chain segment must be positive: {segment!r}")
        values.append(value)
    if not values:
        raise GeometryRefused(
            "CHAIN_EMPTY", "a dimension chain needs at least one segment")
    total = _clean(sum(values))
    rendered = " + ".join(_render_number(item) for item in values)
    calculation = f"{rendered} = {_render_number(total)} mm"
    if field:
        calculation = f"{field}: {calculation}"
    return total, calculation


def _render_number(value: float) -> str:
    if float(value).is_integer():
        return str(int(value))
    return f"{value:g}"


def new_issue_id(*parts: Any, prefix: str = "SS-QA") -> str:
    """A deterministic, collision-resistant issue id for registers."""
    import hashlib

    digest = hashlib.sha256(
        "|".join(str(part) for part in parts).encode("utf-8")).hexdigest()
    return f"{prefix}-{digest[:12].upper()}"
