"""STAGE 51K6 — THE SECTION-PROPERTY INTAKE CONTRACT.

WHAT THIS MODULE IS
===================
The one validated path by which an authoritative section-property record for a
roller section (PFC / UB / UC) becomes a catalogue row the EXISTING matcher and
CAD path can resolve. It was written for the A006 gap — 055X's `230X75PFC`, whose
designation states depth 230 and flange width 75 and whose flange thickness, web
thickness and unit weight are not in the source — but it is deliberately NOT an
A006 exception: the same contract accepts any roller designation, and the only
thing that makes a section resolvable is evidence passing through it.

WHAT IT REFUSES TO DO
=====================
  * It does not infer a missing property. A record without flange thickness, web
    thickness or unit weight is INCOMPLETE, and the catalogue is unchanged.
  * It does not accept a value that contradicts the designation. `230X75PFC`
    states depth 230 and flange width 75; a record stating 240 / 75 is refused
    rather than reconciled.
  * It does not accept an unlabelled or unapproved provenance. Every supplied
    property must name where it came from, and the record must state an
    authorising catalogue or an engineer's approval.
  * It never mutates the module catalogue. `merge_section_rows` returns a NEW
    mapping; a refusal returns none.

THE EXISTING PATH IT ENTERS
===========================
A successful admission produces the EXACT row shape
`app.engineering_data.section_catalogue.CatalogueMatcher` returns — `name`,
`family`, `depth`, `flange_width`, `flange_thickness`, `web_thickness`,
`weight_per_metre` — plus additive provenance keys the builders never read. A
caller merges accepted rows into a catalogue mapping (or feeds the row straight
to a matcher constructed from it); nothing in the CAD engine needs to know an
intake exists.

UNITS
=====
The contract's fields carry their units in their names (`_mm`, `_kg_per_m`), and
only those spellings are accepted. A key spelled with another unit is an unknown
field, not a converted value: this module never converts, rounds or rescales.
"""
from __future__ import annotations

import dataclasses
import math
import re
from collections.abc import Mapping
from types import MappingProxyType
from typing import Any

from app.engineering_data.section_catalogue import (
    CATALOGUE,
    PROVENANCE_HUMAN_CONFIRMED,
    PROVENANCE_KINDS,
    PROVENANCE_LIVE_CATALOGUE_EVIDENCE,
)

__all__ = [
    "SECTION_INTAKE_STATUS_ACCEPTED",
    "SECTION_INTAKE_STATUS_INCOMPLETE",
    "SECTION_INTAKE_STATUS_REJECTED",
    "SECTION_INTAKE_STATUS_REVIEWER_REQUIRED",
    "SECTION_INTAKE_STATUSES",
    "SECTION_PROPERTY_FIELDS",
    "SECTION_PROPERTY_REQUIRED_FIELDS",
    "SECTION_PROVENANCE_REQUIRED_FIELDS",
    "SECTION_PROVENANCE_OPTIONAL_FIELDS",
    "VALUE_SOURCES",
    "APPROVAL_STATUSES",
    "SUPPORTED_ROLLER_FAMILIES",
    "SectionPropertyAdmission",
    "SectionPropertyIntakeRefused",
    "admit_section_properties",
    "catalogue_row_from_record",
    "merge_section_rows",
    "frozen_catalogue",
]

SECTION_INTAKE_STATUS_ACCEPTED = "ACCEPTED"
SECTION_INTAKE_STATUS_INCOMPLETE = "INCOMPLETE"
SECTION_INTAKE_STATUS_REJECTED = "REJECTED"
SECTION_INTAKE_STATUS_REVIEWER_REQUIRED = "REVIEWER_REQUIRED"
SECTION_INTAKE_STATUSES = (
    SECTION_INTAKE_STATUS_ACCEPTED,
    SECTION_INTAKE_STATUS_INCOMPLETE,
    SECTION_INTAKE_STATUS_REJECTED,
    SECTION_INTAKE_STATUS_REVIEWER_REQUIRED,
)

#: Every property a roller section record must state. The designation and family
#: identify the subject; the five measurements are the properties themselves.
SECTION_PROPERTY_FIELDS = (
    "depth_mm",
    "flange_width_mm",
    "flange_thickness_mm",
    "web_thickness_mm",
    "unit_weight_kg_per_m",
)
SECTION_PROPERTY_REQUIRED_FIELDS = ("designation", "family") + SECTION_PROPERTY_FIELDS

#: Provenance must identify the authoritative record, the page it was read from,
#: and the authority that makes it usable. A revision is recorded when stated and
#: is never invented.
SECTION_PROVENANCE_REQUIRED_FIELDS = (
    "catalogue_or_record",
    "source_reference",
    "source_page",
    "approval_status",
    "value_sources",
)
SECTION_PROVENANCE_OPTIONAL_FIELDS = ("revision", "issue_date", "notes")

#: Where each value came from. One label per supplied property, so a catalogue row
#: can never present a record-level stamp as per-value evidence.
VALUE_SOURCE_SOURCE_STATED = "SOURCE_STATED"
VALUE_SOURCE_CATALOGUE_STATED = "CATALOGUE_STATED"
VALUE_SOURCE_ENGINEER_APPROVED = "ENGINEER_APPROVED"
VALUE_SOURCES = (
    VALUE_SOURCE_SOURCE_STATED,
    VALUE_SOURCE_CATALOGUE_STATED,
    VALUE_SOURCE_ENGINEER_APPROVED,
)

#: What authorises the record. A catalogue is authoritative for standard
#: properties; an engineer is authoritative by explicit approval. Anything else —
#: including a pending review — is not an accepted authority.
APPROVAL_AUTHORITATIVE_CATALOGUE = "AUTHORITATIVE_CATALOGUE"
APPROVAL_ENGINEER = "ENGINEER_APPROVED"
APPROVAL_PENDING = "PENDING_REVIEW"
APPROVAL_STATUSES = (
    APPROVAL_AUTHORITATIVE_CATALOGUE,
    APPROVAL_ENGINEER,
    APPROVAL_PENDING,
)

SUPPORTED_ROLLER_FAMILIES = ("PFC", "UB", "UC")

#: Validation ranges are deliberately wide: they exist to catch a unit error or a
#: transposed digit, not to second-guess a real catalogue. A value outside them is
#: refused for a human to re-supply; it is never clamped.
DEPTH_RANGE_MM = (50.0, 2000.0)
FLANGE_WIDTH_RANGE_MM = (25.0, 800.0)
THICKNESS_RANGE_MM = (1.0, 150.0)
UNIT_WEIGHT_RANGE_KG_PER_M = (0.5, 2000.0)

#: `230X75PFC`, `250X90PFC` — the two-dimension spelling the catalogue uses for a
#: channel: depth, then flange width, then the family. The trailing family is
#: mandatory: a bare `230X75` does not state what kind of section it is, and is not
#: guessed.
_DESIGNATION_DIMENSIONS = re.compile(
    r"^(?P<a>\d+(?:\.\d+)?)X(?P<b>\d+(?:\.\d+)?)(?P<family>PFC|UB|UC)$")
#: `310UB40`, `250UB25.7` — the compact universal-beam spelling. It states DEPTH and
#: a nominal weight, not a flange width, so only the depth is cross-checked. The
#: nominal weight is never compared: it differs from a catalogue unit weight by
#: rounding, and that is not a contradiction.
_DESIGNATION_COMPACT = re.compile(
    r"^(?P<a>\d+(?:\.\d+)?)(?P<family>UB|UC)(?P<weight>\d+(?:\.\d+)?)$")
#: The number in a compact UB/UC designation is a NOMINAL depth: the catalogue's actual depth
#: differs from it (150UB18.0 is 155 mm deep, 200UB29.8 is 207 mm).  For the compact form the
#: supplied depth is therefore accepted within this fraction of the stated number and refused
#: beyond it.  The two-dimension form (230X75PFC) still states the exact dimension and is still
#: compared exactly.  Approved by Chad, 9 Nov 2026.
COMPACT_DEPTH_TOLERANCE_FRACTION = 0.05


def _refusal(message: str) -> None:
    raise SectionPropertyIntakeRefused(message)


class SectionPropertyIntakeRefused(ValueError):
    """A record WAS complete enough to compare, but its content is contradictory.

    Missing values are NOT an exception: they are reported as INCOMPLETE by
    `admit_section_properties`. This exception is reserved for a record whose own
    values cannot be true together, so a caller cannot mistake one for the other.
    """


def _number(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    number = float(value)
    if not math.isfinite(number) or number <= 0:
        return None
    return number


def _text(value: Any) -> str | None:
    if isinstance(value, str) and value.strip():
        return value.strip()
    return None


def _normalise_designation(value: str) -> str:
    return re.sub(r"\s+", "", value).upper()


def _range_failure(field: str, value: float, bounds: tuple[float, float]) -> str | None:
    low, high = bounds
    if value < low or value > high:
        return f"{field}={value!r} is outside the accepted range {low}..{high}"
    return None


@dataclasses.dataclass(frozen=True)
class SectionPropertyAdmission:
    """The outcome of one section-property record, accepted or not.

    `catalogue_row` is present ONLY for an ACCEPTED record, and it is a plain dict
    in the exact row shape the existing matcher returns. `missing` names every
    required value the record did not state; `contradictions` names values that
    cannot be true together. `automated_checks` is the checks this contract
    performed; `reviewer_required` names decisions no rule here can make.
    """

    status: str
    designation: str | None
    catalogue_row: Mapping[str, Any] | None
    missing: tuple[str, ...]
    contradictions: tuple[str, ...]
    provenance: Mapping[str, Any] | None
    automated_checks: tuple[str, ...]
    reviewer_required: tuple[str, ...]
    detail: str
    synthetic: bool = False

    @property
    def accepted(self) -> bool:
        return self.status == SECTION_INTAKE_STATUS_ACCEPTED


def admit_section_properties(
    record: Any,
    *,
    synthetic: bool = False,
) -> SectionPropertyAdmission:
    """Admit one authoritative section-property record, or say exactly why not.

    The statuses are deliberately distinct:

      ACCEPTED          every property is present, self-consistent, in range,
                        covered by a value source, and authorised;
      INCOMPLETE        a required property, provenance entry or value source is
                        absent — nothing is inferred;
      REVIEWER_REQUIRED the record is technically complete but its authority is
                        still PENDING_REVIEW, so no acceptance is claimed;
      REJECTED          a supplied value is malformed or contradicts another.

    `synthetic` is the caller's statement that the record is a test fixture. It is
    carried on the admission and into every consumer, so a fixture is never
    presented as a real engineering decision.
    """
    checks: list[str] = []
    missing: list[str] = []
    contradictions: list[str] = []
    reviewer_required: list[str] = []

    if not isinstance(record, Mapping):
        return SectionPropertyAdmission(
            status=SECTION_INTAKE_STATUS_REJECTED, designation=None,
            catalogue_row=None, missing=(), contradictions=(
                f"the record must be a mapping (got {type(record).__name__})",),
            provenance=None, automated_checks=(), reviewer_required=(),
            detail="the record is not a mapping, so no property was read.",
            synthetic=synthetic,
        )

    known = set(SECTION_PROPERTY_REQUIRED_FIELDS) | {"provenance"}
    unknown = sorted(set(record) - known)
    if unknown:
        contradictions.append(
            f"unknown field(s) {unknown}; a value spelled with another unit is not converted")

    for name in SECTION_PROPERTY_REQUIRED_FIELDS:
        if record.get(name) is None:
            missing.append(name)

    designation = _text(record.get("designation"))
    family = _text(record.get("family"))
    normalised = _normalise_designation(designation) if designation else None
    parsed = (
        _DESIGNATION_DIMENSIONS.match(normalised)
        or _DESIGNATION_COMPACT.match(normalised)
        if normalised else None)

    if normalised is not None:
        designation = normalised
    if family is not None:
        family = family.upper()

    if designation is not None and parsed is None:
        contradictions.append(
            f"designation {designation!r} does not state a roller section as "
            "<depth>x<flange-width><family> or <depth><UB|UC><weight>")
    if family is not None and family not in SUPPORTED_ROLLER_FAMILIES:
        contradictions.append(
            f"family {family!r} is not one of {list(SUPPORTED_ROLLER_FAMILIES)}; this "
            "contract reads roller sections, not plates or hollow sections")
    if parsed is not None and family is not None and parsed.group("family") != family:
        contradictions.append(
            f"designation {designation!r} states family {parsed.group('family')!r}, not "
            f"{family!r}")

    values: dict[str, float] = {}
    for name, bounds, unit in (
        ("depth_mm", DEPTH_RANGE_MM, "mm"),
        ("flange_width_mm", FLANGE_WIDTH_RANGE_MM, "mm"),
        ("flange_thickness_mm", THICKNESS_RANGE_MM, "mm"),
        ("web_thickness_mm", THICKNESS_RANGE_MM, "mm"),
        ("unit_weight_kg_per_m", UNIT_WEIGHT_RANGE_KG_PER_M, "kg/m"),
    ):
        raw = record.get(name)
        if raw is None:
            continue
        number = _number(raw)
        if number is None:
            contradictions.append(
                f"{name}={raw!r} is not a positive finite number of {unit}")
            continue
        failure = _range_failure(name, number, bounds)
        if failure is not None:
            contradictions.append(failure)
            continue
        values[name] = number
    checks.append("units: every property is a positive number in the field's own stated unit")

    if parsed is not None:
        stated_a = float(parsed.group("a"))
        stated_b = parsed.groupdict().get("b")
        if "depth_mm" in values:
            if stated_b is None:  # compact UB/UC: the stated number is a nominal depth
                allowed = stated_a * COMPACT_DEPTH_TOLERANCE_FRACTION
                if abs(values["depth_mm"] - stated_a) > allowed:
                    contradictions.append(
                        f"depth_mm={values['depth_mm']!r} contradicts designation "
                        f"{designation!r}, which states a nominal {stated_a!r} (accepted within "
                        f"{COMPACT_DEPTH_TOLERANCE_FRACTION:.0%})")
            elif values["depth_mm"] != stated_a:
                contradictions.append(
                    f"depth_mm={values['depth_mm']!r} contradicts designation {designation!r}, "
                    f"which states {stated_a!r}")
        if stated_b is not None and "flange_width_mm" in values \
                and values["flange_width_mm"] != float(stated_b):
            contradictions.append(
                f"flange_width_mm={values['flange_width_mm']!r} contradicts designation "
                f"{designation!r}, which states {stated_b!r}")
        checks.append(
            "designation: every exact dimension the designation states equals the supplied "
            "property; a compact UB/UC nominal depth is accepted within "
            f"{COMPACT_DEPTH_TOLERANCE_FRACTION:.0%}")

    if "depth_mm" in values and "flange_thickness_mm" in values \
            and not values["depth_mm"] > values["flange_thickness_mm"]:
        contradictions.append("depth_mm must exceed flange_thickness_mm")
    if "flange_width_mm" in values and "web_thickness_mm" in values \
            and not values["flange_width_mm"] > values["web_thickness_mm"]:
        contradictions.append("flange_width_mm must exceed web_thickness_mm")
    if values:
        checks.append(
            "geometry: depth/flange width are greater than the corresponding plate thickness")

    provenance = record.get("provenance")
    provenance_mapping: Mapping[str, Any] | None = None
    if not isinstance(provenance, Mapping):
        missing.append("provenance")
    else:
        provenance_mapping = provenance
        own_missing = [
            name for name in SECTION_PROVENANCE_REQUIRED_FIELDS
            if provenance.get(name) is None
        ]
        missing.extend(f"provenance.{name}" for name in own_missing)
        unknown_provenance = sorted(
            set(provenance) - set(SECTION_PROVENANCE_REQUIRED_FIELDS)
            - set(SECTION_PROVENANCE_OPTIONAL_FIELDS))
        if unknown_provenance:
            contradictions.append(
                f"provenance carries unknown field(s) {unknown_provenance}")
        source_page = provenance.get("source_page")
        if source_page is not None and (
                isinstance(source_page, bool) or not isinstance(source_page, int)
                or source_page < 1):
            contradictions.append(
                f"provenance.source_page={source_page!r} is not a positive whole page number")
        approval = provenance.get("approval_status")
        if approval is not None and approval not in APPROVAL_STATUSES:
            contradictions.append(
                f"provenance.approval_status={approval!r} is not one of "
                f"{list(APPROVAL_STATUSES)}")
        value_sources = provenance.get("value_sources")
        if not isinstance(value_sources, Mapping):
            missing.append("provenance.value_sources")
        else:
            uncovered = [
                name for name in SECTION_PROPERTY_FIELDS if name not in value_sources]
            missing.extend(f"provenance.value_sources.{name}" for name in uncovered)
            invalid = sorted(
                f"{name}={label!r}"
                for name, label in value_sources.items()
                if label not in VALUE_SOURCES)
            if invalid:
                contradictions.append(
                    "provenance.value_sources carries unknown label(s) " + ", ".join(invalid))
        if _text(provenance.get("catalogue_or_record")) is not None \
                and _text(provenance.get("source_reference")) is not None:
            checks.append(
                "provenance: an authoritative catalogue/record and a page reference are named")

    if provenance_mapping is not None:
        approval = provenance_mapping.get("approval_status")
        if approval == APPROVAL_PENDING:
            reviewer_required.append(
                "provenance.approval_status is PENDING_REVIEW: a genuine engineering "
                "reviewer must confirm the record before it is admissible")
        elif approval == APPROVAL_AUTHORITATIVE_CATALOGUE:
            checks.append(
                "authority: the record names an authoritative catalogue as its source")
        elif approval == APPROVAL_ENGINEER:
            checks.append(
                "authority: the record carries an engineer's explicit approval")

    if contradictions:
        return SectionPropertyAdmission(
            status=SECTION_INTAKE_STATUS_REJECTED, designation=designation,
            catalogue_row=None, missing=tuple(missing),
            contradictions=tuple(contradictions), provenance=provenance_mapping,
            automated_checks=tuple(checks), reviewer_required=tuple(reviewer_required),
            detail="the record's own values cannot be true together; nothing was admitted.",
            synthetic=synthetic,
        )
    if missing:
        return SectionPropertyAdmission(
            status=SECTION_INTAKE_STATUS_INCOMPLETE, designation=designation,
            catalogue_row=None, missing=tuple(dict.fromkeys(missing)),
            contradictions=(), provenance=provenance_mapping,
            automated_checks=tuple(checks), reviewer_required=tuple(reviewer_required),
            detail=(
                "the record does not state every required property and its provenance; "
                "nothing was inferred and the catalogue is unchanged."),
            synthetic=synthetic,
        )
    if reviewer_required:
        return SectionPropertyAdmission(
            status=SECTION_INTAKE_STATUS_REVIEWER_REQUIRED, designation=designation,
            catalogue_row=None, missing=(), contradictions=(),
            provenance=provenance_mapping, automated_checks=tuple(checks),
            reviewer_required=tuple(reviewer_required),
            detail=(
                "the record is technically complete, but its authority is still pending a "
                "genuine engineering review; no acceptance is claimed."),
            synthetic=synthetic,
        )

    row = catalogue_row_from_record(
        designation=designation, family=family, values=values,
        provenance=provenance_mapping, synthetic=synthetic)
    checks.append(
        "intake: the row uses the existing catalogue shape and is resolvable by "
        "CatalogueMatcher")
    return SectionPropertyAdmission(
        status=SECTION_INTAKE_STATUS_ACCEPTED, designation=designation,
        catalogue_row=row, missing=(), contradictions=(),
        provenance=provenance_mapping, automated_checks=tuple(checks),
        reviewer_required=(), detail=(
            "every required property is present, self-consistent and authorised; the row "
            "enters the existing catalogue/matcher path."),
        synthetic=synthetic,
    )


def catalogue_row_from_record(
    *,
    designation: str,
    family: str,
    values: Mapping[str, float],
    provenance: Mapping[str, Any] | None,
    synthetic: bool = False,
) -> dict[str, Any]:
    """The existing catalogue row shape, built ONLY from admitted values."""
    approval = None if provenance is None else provenance.get("approval_status")
    if approval == APPROVAL_ENGINEER:
        taxonomy = PROVENANCE_HUMAN_CONFIRMED
    elif approval == APPROVAL_AUTHORITATIVE_CATALOGUE:
        taxonomy = PROVENANCE_LIVE_CATALOGUE_EVIDENCE
    else:  # pragma: no cover — admission refuses anything else
        raise SectionPropertyIntakeRefused(
            f"approval status {approval!r} has no catalogue provenance label")
    if taxonomy not in PROVENANCE_KINDS:  # pragma: no cover — defensive
        raise SectionPropertyIntakeRefused(
            f"catalogue provenance label {taxonomy!r} is not in the catalogue taxonomy")
    return {
        "name": designation,
        "family": family,
        "depth": values["depth_mm"],
        "flange_width": values["flange_width_mm"],
        "flange_thickness": values["flange_thickness_mm"],
        "web_thickness": values["web_thickness_mm"],
        "weight_per_metre": values["unit_weight_kg_per_m"],
        "provenance": taxonomy,
        # Additive keys the builders never read; they make the intake auditable
        # without changing the row contract.
        "intake_provenance": dict(provenance or {}),
        "intake_synthetic": bool(synthetic),
    }


def merge_section_rows(
    accepted_rows: Mapping[str, Mapping[str, Any]],
    *,
    base: Mapping[str, Mapping[str, Any]] | None = None,
) -> dict[str, Mapping[str, Any]]:
    """The base catalogue plus accepted rows, as a NEW mapping, or a refusal.

    A base row whose geometry differs from the accepted row is a SOURCE-OF-TRUTH
    CONFLICT and is refused rather than overwritten: the caller must route it to
    review, exactly as `app.engineering_data.source_of_truth` requires. A base
    row's weight is never overwritten either; a differing accepted weight is
    carried beside it as evidence.

    Nothing here mutates `base` (or `CATALOGUE`), and nothing writes anywhere.
    """
    catalogue = CATALOGUE if base is None else base
    merged: dict[str, Mapping[str, Any]] = {
        name: dict(row) for name, row in catalogue.items()}

    geometry_keys = ("depth", "flange_width", "flange_thickness", "web_thickness")
    for name, accepted in accepted_rows.items():
        if not isinstance(name, str) or not name.strip():
            raise SectionPropertyIntakeRefused(
                "an accepted row was supplied without a designation")
        if not isinstance(accepted, Mapping):
            raise SectionPropertyIntakeRefused(
                f"accepted row {name!r} is not a mapping")
        existing = merged.get(name)
        if existing is None:
            merged[name] = dict(accepted)
            continue
        conflicts = [
            (key, existing.get(key), accepted.get(key))
            for key in geometry_keys
            if existing.get(key) is not None and accepted.get(key) is not None
            and existing.get(key) != accepted.get(key)
        ]
        if conflicts:
            raise SectionPropertyIntakeRefused(
                f"accepted row {name!r} conflicts with the catalogue's own geometry "
                f"{conflicts}; the conflict is routed to review, never overwritten")
        row = dict(existing)
        for key, value in accepted.items():
            if key == "weight_per_metre" and existing.get(key) not in (None, value):
                row["intake_unit_weight_kg_per_m"] = value
                continue
            row.setdefault(key, value)
        merged[name] = row
    return merged


def frozen_catalogue(rows: Mapping[str, Mapping[str, Any]]) -> Mapping[str, Mapping[str, Any]]:
    """A frozen mapping in the same shape `CatalogueMatcher(catalogue=...)` accepts."""
    return MappingProxyType({
        name: MappingProxyType(dict(row)) for name, row in rows.items()})
