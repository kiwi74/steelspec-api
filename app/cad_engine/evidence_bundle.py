"""STAGE 51K7 — THE PORTABLE A006 EVIDENCE BUNDLE.

WHAT THIS MODULE IS
===================
A versioned, schema-validated, deterministically serialised container for the
evidence Stage 51K6 knows how to admit. It exists so Blair's evidence can be
written down once, preserved, moved, reloaded and re-validated WITHOUT an
in-memory ledger, and so a reviewer can see — before anything is recorded — what
the existing application would ACCEPT, REJECT or continue to BLOCK.

WHAT IT DOES NOT DO
===================
  * It does not duplicate the 51K6 validators. A bundle carries the evidence AS
    SUPPLIED; `dry_run_bundle` replays it through `admit_section_properties`,
    `admit_welded_joint`, `merge_section_rows`, `CatalogueMatcher` and
    `reviewed_source_identity_failure`, exactly as the live intake does.
  * It does not write. There is no database, Storage, network, credential or
    filesystem access here. `save_bundle` writes a local JSON file the caller
    named; nothing else.
  * It does not approve anything. A dry run has no vocabulary for "approved",
    "persisted" or "fabrication-ready": those fields are fixed False.
  * It does not invent engineering values. Empty fields stay empty and are
    reported as MISSING/INCOMPLETE.

TWO DIFFERENT INTEGRITY FACTS
=============================
`integrity.digest` is the SHA-256 of the bundle's canonical content (everything
except the integrity block). It detects ACCIDENTAL MODIFICATION — a changed
value, a dropped field, a truncated file.

It is NOT authentication. It proves nothing about the engineering source and
nothing about who wrote the bundle. A person can edit a bundle and recompute its
digest. The manifest therefore carries `meaning = "BUNDLE_INTEGRITY_ONLY"` and
`authenticity = "NOT_VERIFIED"`, and every report repeats that distinction.

DETERMINISM
===========
Serialisation is canonical (sorted keys, compact separators, UTF-8, no
timestamps, no locale-dependent text), so the same content always produces the
same bytes and the same digest. The digest covers parsed CONTENT, not byte
layout: reformatting whitespace does not change it, and changing a value does.

VERSIONING
==========
`schema` names the format and `version` is a whole number. An unknown schema is
`BUNDLE_SCHEMA_UNRECOGNIZED`; an unsupported whole-number version is
`BUNDLE_VERSION_UNSUPPORTED`; a non-numeric version is `BUNDLE_VERSION_MALFORMED`.
None of them is read as "probably version 1".
"""
from __future__ import annotations

import copy
import dataclasses
import hashlib
import json
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from app.cad_engine.a006_evidence_readiness import (
    A006EvidenceReadiness,
    build_a006_evidence_readiness,
)
from app.cad_engine.evidence_intake import (
    INTAKE_STATUS_ACCEPTED,
    INTAKE_STATUS_BLOCKED_UNSUPPORTED_TOPOLOGY,
    INTAKE_STATUS_INCOMPLETE,
    INTAKE_STATUS_REJECTED,
    INTAKE_STATUS_REVIEWER_REQUIRED,
    KIND_SECTION_PROPERTIES,
    KIND_WELDED_JOINT,
    WELDED_REVIEW_DECISIONS,
    EvidenceIntakeLedger,
    IntakeRecord,
    WeldedReviewDecision,
    admit_welded_joint,
)
from app.engineering_data.section_catalogue import CATALOGUE, CatalogueMatcher
from app.engineering_data.section_property_intake import (
    SECTION_INTAKE_STATUS_ACCEPTED,
    SECTION_INTAKE_STATUS_INCOMPLETE,
    SECTION_INTAKE_STATUS_REJECTED,
    SECTION_INTAKE_STATUS_REVIEWER_REQUIRED,
    SectionPropertyAdmission,
    SectionPropertyIntakeRefused,
    admit_section_properties,
    merge_section_rows,
)
from app.production_reviewed_source_identity import (
    ReviewedDocumentIdentity,
    reviewed_source_identity_failure,
)

__all__ = [
    "BUNDLE_SCHEMA",
    "BUNDLE_VERSION",
    "SUPPORTED_BUNDLE_VERSIONS",
    "BUNDLE_STATE_MISSING",
    "BUNDLE_STATE_PENDING",
    "BUNDLE_STATE_REJECTED",
    "BUNDLE_STATE_ACCEPTED",
    "BUNDLE_STATE_INCOMPLETE",
    "BUNDLE_STATE_BLOCKED",
    "BUNDLE_STATES",
    "BUNDLE_REFUSALS",
    "EvidenceBundleRefused",
    "LoadedBundle",
    "BundleDryRun",
    "new_bundle",
    "empty_a006_bundle",
    "export_bundle_from_ledger",
    "seal_bundle",
    "bundle_digest",
    "serialize_bundle",
    "save_bundle",
    "load_bundle",
    "load_bundle_file",
    "dry_run_bundle",
]

BUNDLE_SCHEMA = "steelspec-a006-evidence-bundle"
BUNDLE_VERSION = 1
SUPPORTED_BUNDLE_VERSIONS = (BUNDLE_VERSION,)

BUNDLE_STATE_MISSING = "MISSING"
BUNDLE_STATE_PENDING = "PENDING"
BUNDLE_STATE_REJECTED = "REJECTED"
BUNDLE_STATE_ACCEPTED = "ACCEPTED"
BUNDLE_STATE_INCOMPLETE = "INCOMPLETE"
BUNDLE_STATE_BLOCKED = "BLOCKED"
BUNDLE_STATES = (
    BUNDLE_STATE_MISSING,
    BUNDLE_STATE_PENDING,
    BUNDLE_STATE_REJECTED,
    BUNDLE_STATE_ACCEPTED,
    BUNDLE_STATE_INCOMPLETE,
    BUNDLE_STATE_BLOCKED,
)

BUNDLE_REFUSAL_MALFORMED = "BUNDLE_MALFORMED"
BUNDLE_REFUSAL_SCHEMA_UNRECOGNIZED = "BUNDLE_SCHEMA_UNRECOGNIZED"
BUNDLE_REFUSAL_VERSION_UNSUPPORTED = "BUNDLE_VERSION_UNSUPPORTED"
BUNDLE_REFUSAL_VERSION_MALFORMED = "BUNDLE_VERSION_MALFORMED"
BUNDLE_REFUSAL_FIELD_MISSING = "BUNDLE_FIELD_MISSING"
BUNDLE_REFUSAL_FIELD_UNKNOWN = "BUNDLE_FIELD_UNKNOWN"
BUNDLE_REFUSAL_STATE_UNKNOWN = "BUNDLE_STATE_UNKNOWN"
BUNDLE_REFUSAL_INTEGRITY_INVALID = "BUNDLE_INTEGRITY_INVALID"
BUNDLE_REFUSAL_DIGEST_MISMATCH = "BUNDLE_DIGEST_MISMATCH"
BUNDLE_REFUSAL_DECLARED_STATE_MISMATCH = "BUNDLE_DECLARED_STATE_MISMATCH"
BUNDLE_REFUSAL_MIXED_AUTHORITY = "BUNDLE_MIXED_AUTHORITY"
BUNDLE_REFUSAL_SUBJECT_AMBIGUOUS = "BUNDLE_SUBJECT_AMBIGUOUS"
BUNDLE_REFUSALS = (
    BUNDLE_REFUSAL_MALFORMED,
    BUNDLE_REFUSAL_SCHEMA_UNRECOGNIZED,
    BUNDLE_REFUSAL_VERSION_UNSUPPORTED,
    BUNDLE_REFUSAL_VERSION_MALFORMED,
    BUNDLE_REFUSAL_FIELD_MISSING,
    BUNDLE_REFUSAL_FIELD_UNKNOWN,
    BUNDLE_REFUSAL_STATE_UNKNOWN,
    BUNDLE_REFUSAL_INTEGRITY_INVALID,
    BUNDLE_REFUSAL_DIGEST_MISMATCH,
    BUNDLE_REFUSAL_DECLARED_STATE_MISMATCH,
    BUNDLE_REFUSAL_MIXED_AUTHORITY,
    BUNDLE_REFUSAL_SUBJECT_AMBIGUOUS,
)

INTEGRITY_SCOPE = "BUNDLE_CONTENT_EXCLUDING_INTEGRITY"
INTEGRITY_MEANING = "BUNDLE_INTEGRITY_ONLY"
INTEGRITY_AUTHENTICITY = "NOT_VERIFIED"

A006_ASSEMBLY_REFERENCE = "A006"
A006_SECTION_DESIGNATION = "230X75PFC"

_BUNDLE_REQUIRED_FIELDS = (
    "schema", "version", "assembly_reference", "synthetic", "source_document",
    "section_properties", "welded_joint", "integrity",
)
_BUNDLE_OPTIONAL_FIELDS = ("notes", "template")
_SOURCE_DOCUMENT_FIELDS = (
    "document_id", "project_id", "drawing_id", "drawing_number", "revision",
    "page_count", "content_sha256",
)
_SECTION_KEYS = ("evidence", "declared_state")
_WELDED_KEYS = ("evidence", "supporting_evidence", "review_decision", "declared_state")
_INTEGRITY_KEYS = ("algorithm", "digest", "scope", "meaning", "authenticity")
_READY_DECISION_KEYS = (
    "decision", "reviewer", "reviewed_at", "evidence", "source_pages", "note")

_STATE_BY_SECTION_STATUS = {
    SECTION_INTAKE_STATUS_ACCEPTED: BUNDLE_STATE_ACCEPTED,
    SECTION_INTAKE_STATUS_INCOMPLETE: BUNDLE_STATE_INCOMPLETE,
    SECTION_INTAKE_STATUS_REJECTED: BUNDLE_STATE_REJECTED,
    SECTION_INTAKE_STATUS_REVIEWER_REQUIRED: BUNDLE_STATE_PENDING,
}
_STATE_BY_INTAKE_STATUS = {
    INTAKE_STATUS_ACCEPTED: BUNDLE_STATE_ACCEPTED,
    INTAKE_STATUS_INCOMPLETE: BUNDLE_STATE_INCOMPLETE,
    INTAKE_STATUS_REJECTED: BUNDLE_STATE_REJECTED,
    INTAKE_STATUS_REVIEWER_REQUIRED: BUNDLE_STATE_PENDING,
    INTAKE_STATUS_BLOCKED_UNSUPPORTED_TOPOLOGY: BUNDLE_STATE_BLOCKED,
}

_HEX_DIGITS = frozenset("0123456789abcdef")


class EvidenceBundleRefused(ValueError):
    """A bundle was not accepted, for the stated reason. Nothing was read as evidence."""

    def __init__(self, code: str, detail: str):
        super().__init__(f"{code}: {detail}")
        self.code = code
        self.detail = detail


def _refuse(code: str, detail: str) -> None:
    raise EvidenceBundleRefused(code, detail)


def _text(value: Any) -> str | None:
    return value.strip() if isinstance(value, str) and value.strip() else None


def _sha256(value: Any) -> str | None:
    text = _text(value)
    if text is None:
        return None
    lowered = text.lower()
    if len(lowered) != 64 or any(character not in _HEX_DIGITS for character in lowered):
        return None
    return lowered


def _page_count(value: Any) -> int | None:
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        return None
    return value


# ======================================================================================
# Canonical bytes and the integrity digest
# ======================================================================================
def _canonical_bytes(payload: Mapping[str, Any]) -> bytes:
    return json.dumps(
        payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False,
        allow_nan=False,
    ).encode("utf-8")


def bundle_digest(payload: Mapping[str, Any]) -> str:
    """The SHA-256 of the bundle's canonical content, excluding `integrity`."""
    if not isinstance(payload, Mapping):
        raise TypeError(
            f"payload must be a mapping (got {type(payload).__name__}).")
    content = {key: value for key, value in payload.items() if key != "integrity"}
    return hashlib.sha256(_canonical_bytes(content)).hexdigest()


def _integrity_block(digest: str) -> dict[str, str]:
    return {
        "algorithm": "sha256",
        "digest": digest,
        "scope": INTEGRITY_SCOPE,
        "meaning": INTEGRITY_MEANING,
        "authenticity": INTEGRITY_AUTHENTICITY,
    }


def seal_bundle(payload: Mapping[str, Any]) -> dict[str, Any]:
    """A new bundle with its integrity digest computed over content."""
    sealed = {
        key: copy.deepcopy(value) for key, value in payload.items()
        if key != "integrity"}
    sealed["integrity"] = _integrity_block(bundle_digest(sealed))
    return sealed


# ======================================================================================
# Building a bundle
# ======================================================================================
def _normalise_source_document(value: Any) -> dict[str, Any]:
    if value is None:
        return {name: None for name in _SOURCE_DOCUMENT_FIELDS}
    if not isinstance(value, Mapping):
        _refuse(
            BUNDLE_REFUSAL_MALFORMED,
            f"source_document must be a mapping or null (got {type(value).__name__})")
    unknown = sorted(set(value) - set(_SOURCE_DOCUMENT_FIELDS))
    missing = [name for name in _SOURCE_DOCUMENT_FIELDS if name not in value]
    if unknown:
        _refuse(BUNDLE_REFUSAL_FIELD_UNKNOWN,
                f"source_document names unknown field(s) {unknown}")
    if missing:
        _refuse(BUNDLE_REFUSAL_FIELD_MISSING,
                f"source_document is missing field(s) {missing}; an absent value is null, "
                "not omitted")
    page_count = value.get("page_count")
    if page_count is not None and _page_count(page_count) is None:
        _refuse(
            BUNDLE_REFUSAL_MALFORMED,
            "source_document.page_count must be a positive whole number or null")
    content_sha256 = value.get("content_sha256")
    if content_sha256 is not None and _sha256(content_sha256) is None:
        _refuse(
            BUNDLE_REFUSAL_MALFORMED,
            "source_document.content_sha256 must be a 64-character SHA-256 or null")
    return {
        "document_id": _text(value.get("document_id")),
        "project_id": _text(value.get("project_id")),
        "drawing_id": _text(value.get("drawing_id")),
        "drawing_number": _text(value.get("drawing_number")),
        "revision": _text(value.get("revision")),
        "page_count": None if page_count is None else _page_count(page_count),
        "content_sha256": None if content_sha256 is None else _sha256(content_sha256),
    }


def _normalise_review_decision(value: Any) -> dict[str, Any] | None:
    if value is None:
        return None
    if isinstance(value, WeldedReviewDecision):
        value = value.as_mapping()
    if not isinstance(value, Mapping):
        _refuse(
            BUNDLE_REFUSAL_MALFORMED,
            f"review_decision must be a mapping or null (got {type(value).__name__})")
    unknown = sorted(set(value) - set(_READY_DECISION_KEYS))
    if unknown:
        _refuse(BUNDLE_REFUSAL_FIELD_UNKNOWN,
                f"review_decision names unknown field(s) {unknown}")
    decision = value.get("decision")
    if decision not in WELDED_REVIEW_DECISIONS:
        _refuse(
            BUNDLE_REFUSAL_MALFORMED,
            f"review_decision.decision must be one of {list(WELDED_REVIEW_DECISIONS)} "
            f"(got {decision!r})")
    pages = value.get("source_pages", ())
    if pages is None:
        pages = ()
    if isinstance(pages, (str, bytes)) or not isinstance(pages, Sequence):
        _refuse(BUNDLE_REFUSAL_MALFORMED,
                "review_decision.source_pages must be a sequence of page numbers")
    normalised_pages = []
    for page in pages:
        if _page_count(page) is None:
            _refuse(BUNDLE_REFUSAL_MALFORMED,
                    f"review_decision.source_pages carries non-page value {page!r}")
        normalised_pages.append(page)
    return {
        "decision": decision,
        "reviewer": _text(value.get("reviewer")),
        "reviewed_at": _text(value.get("reviewed_at")),
        "evidence": _text(value.get("evidence")),
        "source_pages": normalised_pages,
        "note": _text(value.get("note")),
    }


def _state_for_section(admission: SectionPropertyAdmission | None) -> str:
    if admission is None:
        return BUNDLE_STATE_MISSING
    return _STATE_BY_SECTION_STATUS.get(admission.status, BUNDLE_STATE_REJECTED)


def _state_for_welded(record: IntakeRecord | None) -> str:
    if record is None:
        return BUNDLE_STATE_MISSING
    return _STATE_BY_INTAKE_STATUS.get(record.status, BUNDLE_STATE_REJECTED)


def _state_for_section_record(record: IntakeRecord | None) -> str:
    if record is None:
        return BUNDLE_STATE_MISSING
    if record.section_admission is not None:
        return _state_for_section(record.section_admission)
    return _STATE_BY_INTAKE_STATUS.get(record.status, BUNDLE_STATE_REJECTED)


def _decision_object(value: Mapping[str, Any] | None) -> WeldedReviewDecision | None:
    if value is None:
        return None
    return WeldedReviewDecision(
        decision=value["decision"],
        reviewer=value.get("reviewer"),
        reviewed_at=value.get("reviewed_at"),
        evidence=value.get("evidence"),
        source_pages=tuple(value.get("source_pages") or ()),
        note=value.get("note"),
    )


def new_bundle(
    *,
    assembly_reference: str = A006_ASSEMBLY_REFERENCE,
    synthetic: bool,
    source_document: Any = None,
    section_evidence: Any = None,
    section_state: str | None = None,
    welded_evidence: Any = None,
    supporting_evidence: Any = None,
    review_decision: Any = None,
    welded_state: str | None = None,
    notes: Sequence[str] = (),
    template: bool = False,
) -> dict[str, Any]:
    """A sealed bundle from evidence AS SUPPLIED, with its observed states.

    The declared states are COMPUTED by the 51K6 validators unless supplied. A
    caller may supply them (for example a preserved bundle that stated a state),
    and the dry run then checks that the declaration still agrees with what the
    validators say — a disagreement is never silently accepted.
    """
    if not isinstance(assembly_reference, str) or not assembly_reference.strip():
        _refuse(BUNDLE_REFUSAL_MALFORMED,
                "assembly_reference must be a non-empty string")
    if not isinstance(synthetic, bool):
        _refuse(BUNDLE_REFUSAL_MALFORMED, "synthetic must be true or false")
    if any(not isinstance(note, str) for note in notes):
        _refuse(BUNDLE_REFUSAL_MALFORMED, "notes must be strings")
    if not isinstance(template, bool):
        _refuse(BUNDLE_REFUSAL_MALFORMED, "template must be true or false")

    normalised_decision = _normalise_review_decision(review_decision)

    section_admission = (
        admit_section_properties(section_evidence, synthetic=synthetic)
        if section_evidence is not None else None)
    computed_section_state = _state_for_section(section_admission)
    if section_state is None:
        section_state = computed_section_state

    welded_record = (
        admit_welded_joint(
            welded_evidence, supporting_evidence=supporting_evidence,
            review_decision=_decision_object(normalised_decision),
            synthetic=synthetic)
        if welded_evidence is not None else None)
    computed_welded_state = _state_for_welded(welded_record)
    if welded_state is None:
        welded_state = computed_welded_state

    for label, state in (("section", section_state), ("welded", welded_state)):
        if state not in BUNDLE_STATES:
            _refuse(BUNDLE_REFUSAL_STATE_UNKNOWN,
                    f"{label} state {state!r} is not one of {list(BUNDLE_STATES)}")

    payload = {
        "schema": BUNDLE_SCHEMA,
        "version": BUNDLE_VERSION,
        "assembly_reference": assembly_reference.strip(),
        "synthetic": synthetic,
        "source_document": _normalise_source_document(source_document),
        "section_properties": {
            "evidence": copy.deepcopy(section_evidence),
            "declared_state": section_state,
        },
        "welded_joint": {
            "evidence": copy.deepcopy(welded_evidence),
            "supporting_evidence": copy.deepcopy(supporting_evidence),
            "review_decision": normalised_decision,
            "declared_state": welded_state,
        },
        "notes": list(notes),
        "template": template,
    }
    return seal_bundle(payload)


def empty_a006_bundle(
    *, assembly_reference: str = A006_ASSEMBLY_REFERENCE,
    notes: Sequence[str] = (
        "TEMPLATE — INCOMPLETE. This bundle contains no engineering values and no "
        "reviewer approval.",
        "Supply 230X75PFC's flange/web thicknesses and unit weight with provenance; "
        "supply the reviewed welded joint and its attachment/location evidence.",
    ),
) -> dict[str, Any]:
    """The empty A006 template: explicit MISSING states, no values, sealed."""
    return new_bundle(
        assembly_reference=assembly_reference,
        synthetic=True,
        source_document=None,
        section_evidence=None,
        welded_evidence=None,
        notes=notes,
        template=True,
    )


def export_bundle_from_ledger(
    ledger: EvidenceIntakeLedger,
    *,
    assembly_reference: str = A006_ASSEMBLY_REFERENCE,
    source_document: Any = None,
    section_subject: str = A006_SECTION_DESIGNATION,
    welded_subject: str | None = None,
    synthetic: bool | None = None,
    notes: Sequence[str] = (),
) -> dict[str, Any]:
    """Export the ledger's latest evidence for one section and one welded joint.

    The bundle carries the evidence AS SUPPLIED (`raw_evidence`), not the admitted
    payload, so reload re-runs the same validators rather than trusting an earlier
    decision. `synthetic` is derived from the exported records unless stated; a
    ledger mixing synthetic and real records is refused.
    """
    if not isinstance(ledger, EvidenceIntakeLedger):
        raise TypeError("ledger must be an EvidenceIntakeLedger.")

    section_record = ledger.latest_for(section_subject)
    if section_record is not None and section_record.kind != KIND_SECTION_PROPERTIES:
        section_record = None

    welded_records = [
        record for record in ledger.latest_welded_decisions()
        if welded_subject is None or record.subject == welded_subject
    ]
    if len(welded_records) > 1:
        _refuse(
            BUNDLE_REFUSAL_SUBJECT_AMBIGUOUS,
            f"the ledger holds {len(welded_records)} welded subjects; name the one this "
            "bundle is about")
    welded_record = welded_records[0] if welded_records else None

    chosen = [record for record in (section_record, welded_record) if record is not None]
    if synthetic is None:
        flags = {record.synthetic for record in chosen}
        if len(flags) > 1:
            _refuse(
                BUNDLE_REFUSAL_MIXED_AUTHORITY,
                "the exported records mix synthetic fixtures and non-synthetic evidence; a "
                "bundle has ONE authority statement")
        synthetic = flags.pop() if flags else False

    return new_bundle(
        assembly_reference=assembly_reference,
        synthetic=synthetic,
        source_document=source_document,
        section_evidence=(
            None if section_record is None else section_record.raw_evidence),
        section_state=_state_for_section_record(section_record),
        welded_evidence=(
            None if welded_record is None else welded_record.raw_evidence),
        supporting_evidence=(
            None if welded_record is None else welded_record.supporting_evidence),
        review_decision=(
            None if welded_record is None else welded_record.review_decision),
        welded_state=_state_for_welded(welded_record),
        notes=notes,
    )


# ======================================================================================
# Serialisation and loading
# ======================================================================================
def serialize_bundle(bundle: Mapping[str, Any]) -> bytes:
    """The canonical bytes of a sealed bundle, or a refusal.

    A mapping without `integrity` is sealed first (so a freshly built payload can be
    written); a mapping WITH an integrity block must verify, or it is refused.
    """
    if not isinstance(bundle, Mapping):
        raise TypeError(f"bundle must be a mapping (got {type(bundle).__name__}).")
    if "integrity" not in bundle:
        bundle = seal_bundle(bundle)
    validate_bundle_structure(bundle)
    return _canonical_bytes(bundle)


def save_bundle(bundle: Mapping[str, Any], path: str | Path) -> Path:
    """Write the canonical bytes to a LOCAL path. Returns the path written."""
    destination = Path(path)
    destination.write_bytes(serialize_bundle(bundle))
    return destination


@dataclasses.dataclass(frozen=True)
class LoadedBundle:
    """A structurally valid, digest-verified bundle."""

    payload: Mapping[str, Any]
    digest: str
    source_label: str | None = None

    @property
    def synthetic(self) -> bool:
        return bool(self.payload.get("synthetic"))

    @property
    def template(self) -> bool:
        return bool(self.payload.get("template", False))

    @property
    def assembly_reference(self) -> str:
        return str(self.payload["assembly_reference"])

    @property
    def section_evidence(self) -> Mapping[str, Any] | None:
        return self.payload["section_properties"]["evidence"]

    @property
    def section_state(self) -> str:
        return str(self.payload["section_properties"]["declared_state"])

    @property
    def welded_evidence(self) -> Mapping[str, Any] | None:
        return self.payload["welded_joint"]["evidence"]

    @property
    def supporting_evidence(self) -> Mapping[str, Any] | None:
        return self.payload["welded_joint"]["supporting_evidence"]

    @property
    def review_decision(self) -> Mapping[str, Any] | None:
        return self.payload["welded_joint"]["review_decision"]

    @property
    def welded_state(self) -> str:
        return str(self.payload["welded_joint"]["declared_state"])

    @property
    def source_document(self) -> Mapping[str, Any]:
        return self.payload["source_document"]


def _pairs_without_duplicates(pairs):
    out: dict[str, Any] = {}
    for key, value in pairs:
        if key in out:
            _refuse(BUNDLE_REFUSAL_MALFORMED,
                    f"the bundle states key {key!r} more than once")
        out[key] = value
    return out


def _parse_bundle_text(text: str) -> Mapping[str, Any]:
    try:
        parsed = json.loads(text, object_pairs_hook=_pairs_without_duplicates)
    except EvidenceBundleRefused:
        raise
    except (TypeError, ValueError) as error:
        _refuse(
            BUNDLE_REFUSAL_MALFORMED,
            f"the bundle is not complete, valid JSON ({type(error).__name__}); a "
            "truncated or malformed artifact is never read as evidence")
    if not isinstance(parsed, Mapping):
        _refuse(BUNDLE_REFUSAL_MALFORMED,
                f"the bundle must be a JSON object (got {type(parsed).__name__})")
    return parsed


def validate_bundle_structure(bundle: Any) -> None:
    """Refuse a bundle whose STRUCTURE, schema or version is not one we read."""
    if not isinstance(bundle, Mapping):
        _refuse(BUNDLE_REFUSAL_MALFORMED,
                f"the bundle must be a mapping (got {type(bundle).__name__})")
    unknown = sorted(
        set(bundle) - set(_BUNDLE_REQUIRED_FIELDS) - set(_BUNDLE_OPTIONAL_FIELDS))
    if unknown:
        _refuse(BUNDLE_REFUSAL_FIELD_UNKNOWN,
                f"the bundle names unknown top-level field(s) {unknown}")
    missing = [name for name in _BUNDLE_REQUIRED_FIELDS if name not in bundle]
    if missing:
        _refuse(BUNDLE_REFUSAL_FIELD_MISSING,
                f"the bundle is missing required field(s) {missing}")

    if bundle["schema"] != BUNDLE_SCHEMA:
        _refuse(
            BUNDLE_REFUSAL_SCHEMA_UNRECOGNIZED,
            f"schema {bundle['schema']!r} is not {BUNDLE_SCHEMA!r}; a bundle of another "
            "format is never read as this one")
    version = bundle["version"]
    if isinstance(version, bool) or not isinstance(version, int):
        _refuse(BUNDLE_REFUSAL_VERSION_MALFORMED,
                f"version must be a whole number (got {version!r})")
    if version not in SUPPORTED_BUNDLE_VERSIONS:
        _refuse(
            BUNDLE_REFUSAL_VERSION_UNSUPPORTED,
            f"version {version} is not supported (supported: "
            f"{list(SUPPORTED_BUNDLE_VERSIONS)})")

    if not isinstance(bundle["assembly_reference"], str) \
            or not bundle["assembly_reference"].strip():
        _refuse(BUNDLE_REFUSAL_MALFORMED,
                "assembly_reference must be a non-empty string")
    if not isinstance(bundle["synthetic"], bool):
        _refuse(BUNDLE_REFUSAL_MALFORMED, "synthetic must be true or false")
    notes = bundle.get("notes", [])
    if not isinstance(notes, list) or any(not isinstance(note, str) for note in notes):
        _refuse(BUNDLE_REFUSAL_MALFORMED, "notes must be a list of strings")
    if not isinstance(bundle.get("template", False), bool):
        _refuse(BUNDLE_REFUSAL_MALFORMED, "template must be true or false")

    if not isinstance(bundle["source_document"], Mapping):
        _refuse(
            BUNDLE_REFUSAL_MALFORMED,
            "source_document must be a mapping; an absent identity is a mapping of nulls, "
            "never a null")
    _normalise_source_document(bundle["source_document"])

    section = bundle["section_properties"]
    if not isinstance(section, Mapping):
        _refuse(BUNDLE_REFUSAL_MALFORMED, "section_properties must be a mapping")
    _check_keys(section, _SECTION_KEYS, "section_properties")
    if section["evidence"] is not None and not isinstance(section["evidence"], Mapping):
        _refuse(BUNDLE_REFUSAL_MALFORMED,
                "section_properties.evidence must be a mapping or null")
    _check_state(section["declared_state"], "section_properties.declared_state")

    welded = bundle["welded_joint"]
    if not isinstance(welded, Mapping):
        _refuse(BUNDLE_REFUSAL_MALFORMED, "welded_joint must be a mapping")
    _check_keys(welded, _WELDED_KEYS, "welded_joint")
    if welded["evidence"] is not None and not isinstance(welded["evidence"], Mapping):
        _refuse(BUNDLE_REFUSAL_MALFORMED,
                "welded_joint.evidence must be a mapping or null")
    if welded["supporting_evidence"] is not None \
            and not isinstance(welded["supporting_evidence"], Mapping):
        _refuse(BUNDLE_REFUSAL_MALFORMED,
                "welded_joint.supporting_evidence must be a mapping or null")
    _normalise_review_decision(welded["review_decision"])
    _check_state(welded["declared_state"], "welded_joint.declared_state")

    integrity = bundle["integrity"]
    if not isinstance(integrity, Mapping):
        _refuse(BUNDLE_REFUSAL_INTEGRITY_INVALID, "integrity must be a mapping")
    if sorted(integrity) != sorted(_INTEGRITY_KEYS):
        _refuse(
            BUNDLE_REFUSAL_INTEGRITY_INVALID,
            f"integrity must carry exactly {list(_INTEGRITY_KEYS)}")
    if integrity.get("algorithm") != "sha256":
        _refuse(BUNDLE_REFUSAL_INTEGRITY_INVALID,
                f"integrity.algorithm must be 'sha256' (got {integrity.get('algorithm')!r})")
    if integrity.get("scope") != INTEGRITY_SCOPE:
        _refuse(BUNDLE_REFUSAL_INTEGRITY_INVALID,
                f"integrity.scope must be {INTEGRITY_SCOPE!r}")
    if integrity.get("meaning") != INTEGRITY_MEANING:
        _refuse(BUNDLE_REFUSAL_INTEGRITY_INVALID,
                f"integrity.meaning must be {INTEGRITY_MEANING!r}")
    if integrity.get("authenticity") != INTEGRITY_AUTHENTICITY:
        _refuse(BUNDLE_REFUSAL_INTEGRITY_INVALID,
                "integrity.authenticity must state NOT_VERIFIED: a bundle digest never "
                "authenticates the engineering source")
    digest = integrity.get("digest")
    if not isinstance(digest, str) or _sha256(digest) is None:
        _refuse(BUNDLE_REFUSAL_INTEGRITY_INVALID,
                "integrity.digest must be a 64-character SHA-256")
    expected = bundle_digest(bundle)
    if digest.lower() != expected:
        _refuse(
            BUNDLE_REFUSAL_DIGEST_MISMATCH,
            f"the bundle's content hashes to {expected}, but its integrity block states "
            f"{digest.lower()}; a modified or incomplete bundle is never accepted")


def _check_keys(value: Mapping[str, Any], expected: Sequence[str], label: str) -> None:
    unknown = sorted(set(value) - set(expected))
    missing = [name for name in expected if name not in value]
    if unknown:
        _refuse(BUNDLE_REFUSAL_FIELD_UNKNOWN,
                f"{label} names unknown field(s) {unknown}")
    if missing:
        _refuse(BUNDLE_REFUSAL_FIELD_MISSING,
                f"{label} is missing field(s) {missing}")


def _check_state(state: Any, label: str) -> None:
    if state not in BUNDLE_STATES:
        _refuse(BUNDLE_REFUSAL_STATE_UNKNOWN,
                f"{label} must be one of {list(BUNDLE_STATES)} (got {state!r})")


def _verified_payload(bundle: Mapping[str, Any]) -> LoadedBundle:
    validate_bundle_structure(bundle)
    return LoadedBundle(payload=bundle, digest=bundle_digest(bundle))


def load_bundle(source: Any, *, source_label: str | None = None) -> LoadedBundle:
    """A verified bundle from a mapping, JSON text/bytes, or a `LoadedBundle`."""
    if isinstance(source, LoadedBundle):
        return source
    if isinstance(source, Mapping):
        return _verified_payload(source)
    if isinstance(source, (bytes, bytearray)):
        try:
            text = bytes(source).decode("utf-8")
        except UnicodeDecodeError as error:
            _refuse(BUNDLE_REFUSAL_MALFORMED,
                    f"the bundle is not UTF-8 JSON ({type(error).__name__})")
        return _verified_payload(_parse_bundle_text(text))
    if isinstance(source, str):
        return _verified_payload(_parse_bundle_text(source))
    if isinstance(source, Path):
        return load_bundle_file(source)
    raise TypeError(
        "source must be a LoadedBundle, mapping, JSON text/bytes or Path "
        f"(got {type(source).__name__}).")


def load_bundle_file(path: str | Path) -> LoadedBundle:
    """Read and verify a bundle file. A missing or unreadable file is a refusal."""
    location = Path(path)
    try:
        raw = location.read_bytes()
    except OSError as error:
        _refuse(
            BUNDLE_REFUSAL_MALFORMED,
            f"the bundle at {location} could not be read ({type(error).__name__})")
    return load_bundle(raw, source_label=str(location))


# ======================================================================================
# The dry run
# ======================================================================================
@dataclasses.dataclass(frozen=True)
class BundleDryRun:
    """What the existing application WOULD do with this bundle, and nothing more.

    `persisted`, `review_approved` and `fabrication_ready` are fixed False: the dry
    run has no code path that could make them true.
    """

    bundle: LoadedBundle
    source_identity_failure: str | None
    source_identity_statement: str
    section_admission: SectionPropertyAdmission | None
    section_state: str
    matcher_row: Mapping[str, Any] | None
    catalogue_conflict: str | None
    welded_record: IntakeRecord | None
    welded_state: str
    declared_state_findings: tuple[str, ...]
    readiness: A006EvidenceReadiness
    accepted: tuple[str, ...]
    rejected: tuple[str, ...]
    pending: tuple[str, ...]
    missing: tuple[str, ...]
    blocked: tuple[str, ...]
    persisted: bool = False
    review_approved: bool = False
    fabrication_ready: bool = False

    @property
    def digest(self) -> str:
        return self.bundle.digest

    @property
    def integrity_verified(self) -> bool:
        return True

    def as_text(self) -> str:
        lines = [
            f"{self.bundle.assembly_reference} EVIDENCE BUNDLE — DRY RUN (NO WRITES)",
            "=" * 72,
            f"Schema: {BUNDLE_SCHEMA} version {self.bundle.payload['version']}",
            f"Bundle digest: {self.digest}",
            "Digest meaning: BUNDLE_INTEGRITY_ONLY — the bundle's content has not been "
            "modified since sealing.",
            "Source authenticity: NOT_VERIFIED — the digest does NOT authenticate the "
            "engineering source or its author.",
            f"Synthetic: {'YES — test fixtures only' if self.bundle.synthetic else 'no'}",
            f"Template: {'YES — this bundle contains no engineering values' if self.bundle.template else 'no'}",
            "",
            "SOURCE IDENTITY",
            f"  {self.source_identity_statement}",
        ]
        if self.source_identity_failure:
            lines.append(f"  REFUSED: {self.source_identity_failure}")
        for label, values in (
            ("WHAT WOULD BE ACCEPTED", self.accepted),
            ("WHAT WOULD BE REJECTED", self.rejected),
            ("WHAT IS PENDING", self.pending),
            ("WHAT IS MISSING", self.missing),
            ("WHAT REMAINS BLOCKED", self.blocked),
        ):
            lines.extend(["", label])
            lines.extend([f"  - {value}" for value in values] or ["  None recorded."])
        lines.extend([
            "",
            "A006 READINESS",
            self.readiness.as_text(),
            "",
            "STATEMENT",
            "  No catalogue row was persisted. No review was approved or recorded. No "
            "fabrication package exists or is ready.",
        ])
        return "\n".join(lines)


def _source_document_identity(
    source_document: Mapping[str, Any],
) -> ReviewedDocumentIdentity | None:
    document_id = source_document.get("document_id")
    if document_id is None:
        return None
    drawing_id = source_document.get("drawing_id")
    return ReviewedDocumentIdentity(
        document_id=document_id,
        project_id=source_document.get("project_id"),
        page_count=source_document.get("page_count"),
        content_sha256=source_document.get("content_sha256"),
        revision_label=source_document.get("revision"),
        drawing_ids=((drawing_id,) if drawing_id else ()),
    )


def _cited_pages(
    section_evidence: Mapping[str, Any] | None,
    welded_supporting: Mapping[str, Any] | None,
    review_decision: Mapping[str, Any] | None,
) -> tuple[tuple[str, Any], ...]:
    """Every page the bundle cites, with the evidence that cites it."""
    pages: list[tuple[str, Any]] = []
    if isinstance(section_evidence, Mapping):
        provenance = section_evidence.get("provenance")
        if isinstance(provenance, Mapping) and provenance.get("source_page") is not None:
            pages.append(("section provenance", provenance.get("source_page")))
    if isinstance(welded_supporting, Mapping):
        supplied = welded_supporting.get("source_pages")
        if isinstance(supplied, Sequence) and not isinstance(supplied, (str, bytes)):
            for page in supplied:
                pages.append(("welded supporting evidence", page))
    if isinstance(review_decision, Mapping):
        supplied = review_decision.get("source_pages")
        if isinstance(supplied, Sequence) and not isinstance(supplied, (str, bytes)):
            for page in supplied:
                pages.append(("welded review decision", page))
    return tuple(pages)


def dry_run_bundle(source: Any, *, catalogue: Mapping[str, Any] | None = None) -> BundleDryRun:
    """Replay a bundle through the EXISTING validators, writing nothing.

    `catalogue` is the base the section matcher reads; it defaults to the module
    catalogue and is NEVER modified. An accepted section row is merged into a NEW
    mapping for the matcher, which is the same "accepted evidence becomes
    available" path Stage 51K6 built.
    """
    bundle = load_bundle(source)
    payload = bundle.payload
    source_document = payload["source_document"]
    synthetic = bundle.synthetic

    # ---- 1. REPLAY THROUGH THE 51K6 INTAKE (same validators, fresh ledger) ----
    replay = EvidenceIntakeLedger()
    section_record = (
        replay.record_section_properties(bundle.section_evidence, synthetic=synthetic)
        if bundle.section_evidence is not None else None)
    welded_record = None
    if bundle.welded_evidence is not None:
        try:
            decision = _decision_object(bundle.review_decision)
            welded_record = replay.record_welded_joint(
                bundle.welded_evidence,
                supporting_evidence=bundle.supporting_evidence,
                review_decision=decision,
                synthetic=synthetic,
            )
        except ValueError as refused:
            # A decision mapping that cannot even be constructed is a REJECTED
            # joint, not a crash: the bundle is readable but its evidence is not.
            welded_record = admit_welded_joint(
                bundle.welded_evidence,
                supporting_evidence=bundle.supporting_evidence,
                review_decision=None,
                synthetic=synthetic,
            )
            welded_record = dataclasses.replace(
                welded_record,
                status=INTAKE_STATUS_REJECTED,
                detail=f"the review decision could not be read: {refused}",
            )

    section_admission = None if section_record is None else section_record.section_admission
    section_state = _state_for_section_record(section_record)
    welded_state = _state_for_welded(welded_record)

    declared_state_findings: list[str] = []
    if section_state != bundle.section_state:
        declared_state_findings.append(
            f"{BUNDLE_REFUSAL_DECLARED_STATE_MISMATCH}: section_properties declares "
            f"{bundle.section_state!r}, but the validators say {section_state!r}")
    if welded_state != bundle.welded_state:
        declared_state_findings.append(
            f"{BUNDLE_REFUSAL_DECLARED_STATE_MISMATCH}: welded_joint declares "
            f"{bundle.welded_state!r}, but the validators say {welded_state!r}")

    # ---- 2. THE SOURCE IDENTITY (the 51K6 boundary, reused) ------------------
    identity = _source_document_identity(source_document)
    cited = _cited_pages(
        bundle.section_evidence, bundle.supporting_evidence, bundle.review_decision)
    source_failure: str | None = None
    if identity is None:
        source_statement = (
            "No project_documents identity was supplied, so the bundle is UNSCOPED; no "
            "document id was fabricated and no page was bounded against a document.")
    else:
        first_failure = None
        for subject, page in cited:
            failure = reviewed_source_identity_failure(
                project_id=source_document.get("project_id") or "",
                document_id=identity.document_id,
                identity=identity,
                collection_source_sha256=source_document.get("content_sha256"),
                recorded_pages=(page,),
                recorded_drawing_ids=(
                    (source_document.get("drawing_id"),)
                    if source_document.get("drawing_id") else ()),
                recorded_revision=source_document.get("revision"),
            )
            if failure is not None:
                first_failure = f"{subject}: {failure}"
                break
        if first_failure is None:
            # The document-level agreements (project, drawing, revision, hash) are
            # checked once, without a page, so a mismatch that is not page-local is
            # still refused.
            first_failure = reviewed_source_identity_failure(
                project_id=source_document.get("project_id") or "",
                document_id=identity.document_id,
                identity=identity,
                collection_source_sha256=source_document.get("content_sha256"),
                recorded_drawing_ids=(
                    (source_document.get("drawing_id"),)
                    if source_document.get("drawing_id") else ()),
                recorded_revision=source_document.get("revision"),
            )
        source_failure = first_failure
        source_statement = (
            f"Document {identity.document_id} is asserted by the bundle with "
            f"{identity.page_count if identity.page_count is not None else 'no'} page(s), "
            f"revision {identity.revision_label!r}. The bundle states these facts; the "
            "document row was NOT read, so agreement with the database is not "
            "independently verified.")

    # ---- 3. THE EXISTING SECTION MATCHER, OVER A COPY ------------------------
    base = CATALOGUE if catalogue is None else catalogue
    base_before = {name: dict(row) for name, row in base.items()}
    designation = None
    matcher_row = None
    catalogue_conflict: str | None = None
    if isinstance(bundle.section_evidence, Mapping):
        designation = _text(
            bundle.section_evidence.get("designation")
            or bundle.section_evidence.get("name"))
    if designation:
        matcher_row = CatalogueMatcher(catalogue=base).match(designation)
    if section_admission is not None and section_admission.accepted:
        try:
            merged = merge_section_rows(
                {section_admission.designation: section_admission.catalogue_row},
                base=base)
            matcher_row = CatalogueMatcher(catalogue=merged).match(designation)
        except SectionPropertyIntakeRefused as refused:
            catalogue_conflict = str(refused)
            matcher_row = None
    if {name: dict(row) for name, row in base.items()} != base_before:  # pragma: no cover
        raise AssertionError("the dry run modified the supplied catalogue")

    # ---- 4. THE PLAIN-LANGUAGE OUTCOMES --------------------------------------
    accepted: list[str] = []
    rejected: list[str] = []
    pending: list[str] = []
    missing: list[str] = []
    blocked: list[str] = []

    if section_record is None:
        missing.append(
            f"section {A006_SECTION_DESIGNATION}: no section-property evidence was "
            "supplied (MISSING)")
    elif section_admission is not None:
        if section_admission.accepted:
            accepted.append(
                f"section {section_admission.designation}: the properties would be "
                "admitted as a catalogue row and the existing matcher would resolve it "
                "(NOT persisted by this dry run)")
            if matcher_row is None:  # pragma: no cover — defensive
                blocked.append(
                    "section: the row was admitted but the matcher did not resolve it")
        elif section_admission.status == SECTION_INTAKE_STATUS_INCOMPLETE:
            pending.append(
                "section: INCOMPLETE — missing " + ", ".join(section_admission.missing))
        elif section_admission.status == SECTION_INTAKE_STATUS_REJECTED:
            rejected.append(
                "section: REJECTED — " + "; ".join(section_admission.contradictions))
        elif section_admission.status == SECTION_INTAKE_STATUS_REVIEWER_REQUIRED:
            pending.append(
                "section: PENDING a genuine engineering review — "
                + "; ".join(section_admission.reviewer_required))
    if catalogue_conflict is not None:
        blocked.append(f"section: catalogue conflict — {catalogue_conflict}")

    if welded_record is None:
        missing.append(
            "welded joint: no reviewed welded-joint evidence was supplied (MISSING)")
    elif welded_record.status == INTAKE_STATUS_ACCEPTED:
        accepted.append(
            "welded joint: the definition and its attachment/location evidence would "
            "pass the existing review validator; this dry run has NOT recorded or "
            "approved it")
    elif welded_record.status == INTAKE_STATUS_INCOMPLETE:
        pending.append(
            "welded joint: INCOMPLETE — missing " + ", ".join(welded_record.missing))
    elif welded_record.status == INTAKE_STATUS_REVIEWER_REQUIRED:
        pending.append(
            "welded joint: PENDING a genuine engineering review — "
            + "; ".join(welded_record.reviewer_required))
    elif welded_record.status == INTAKE_STATUS_REJECTED:
        rejected.append(
            "welded joint: REJECTED — " + "; ".join(welded_record.contradictions))
    elif welded_record.status == INTAKE_STATUS_BLOCKED_UNSUPPORTED_TOPOLOGY:
        blocked.append(
            "welded joint: BLOCKED — " + "; ".join(welded_record.contradictions))

    if source_failure is not None:
        blocked.append(f"source identity: {source_failure}")
    for finding in declared_state_findings:
        blocked.append(f"bundle consistency: {finding}")

    readiness = build_a006_evidence_readiness(
        ledger=replay,
        section_subject=designation or A006_SECTION_DESIGNATION,
        assembly_reference=bundle.assembly_reference,
    )

    return BundleDryRun(
        bundle=bundle,
        source_identity_failure=source_failure,
        source_identity_statement=source_statement,
        section_admission=section_admission,
        section_state=section_state,
        matcher_row=matcher_row,
        catalogue_conflict=catalogue_conflict,
        welded_record=welded_record,
        welded_state=welded_state,
        declared_state_findings=tuple(declared_state_findings),
        readiness=readiness,
        accepted=tuple(accepted),
        rejected=tuple(rejected),
        pending=tuple(pending),
        missing=tuple(missing),
        blocked=tuple(blocked),
    )
