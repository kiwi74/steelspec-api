"""STAGE 51K7 — PORTABLE A006 EVIDENCE BUNDLE.

WHAT THIS FILE PROVES
=====================
  * an intake record can be exported, saved, reloaded and re-validated without an
    in-memory ledger;
  * serialisation is deterministic and the digest detects accidental modification;
  * a tampered, truncated, malformed, unknown-schema or unsupported-version bundle
    is refused, never silently read;
  * the digest is integrity only — the manifest says source authenticity is NOT
    verified;
  * the bundle carries evidence AS SUPPLIED and the dry run re-runs the Stage
    51K6 validators and the existing matcher;
  * incomplete, contradictory, pending, rejected and blocked evidence is reported
    as such, and nothing is persisted, promoted or approved;
  * A006 remains PILOT/BLOCKED while its real engineering evidence is missing.

Every fixture is explicitly synthetic. No database, Storage, network, model or
credential is touched; the only file written is the one a test names.
"""
from __future__ import annotations

import json
import os

os.environ.setdefault(
    "SUPABASE_URL", "https://stage51k7.test.supabase.co")
os.environ.setdefault(
    "SUPABASE_SERVICE_ROLE_KEY", "stage51k7-placeholder-not-a-credential")

import pytest  # noqa: E402

from app.cad_engine import evidence_bundle as bundle_module  # noqa: E402
from app.cad_engine.evidence_bundle import (  # noqa: E402
    BUNDLE_SCHEMA,
    BUNDLE_STATE_ACCEPTED,
    BUNDLE_STATE_BLOCKED,
    BUNDLE_STATE_INCOMPLETE,
    BUNDLE_STATE_MISSING,
    BUNDLE_STATE_PENDING,
    BUNDLE_STATE_REJECTED,
    BUNDLE_VERSION,
    EvidenceBundleRefused,
    dry_run_bundle,
    empty_a006_bundle,
    export_bundle_from_ledger,
    load_bundle,
    load_bundle_file,
    new_bundle,
    save_bundle,
    seal_bundle,
    serialize_bundle,
)
from app.cad_engine.evidence_intake import (  # noqa: E402
    INTAKE_STATUS_ACCEPTED,
    INTAKE_STATUS_BLOCKED_UNSUPPORTED_TOPOLOGY,
    INTAKE_STATUS_INCOMPLETE,
    INTAKE_STATUS_REVIEWER_REQUIRED,
    WELDED_JOINT_REQUIRED_FIELDS,
    EvidenceIntakeLedger,
    WeldedReviewDecision,
)
from app.engineering_data.section_catalogue import CATALOGUE  # noqa: E402
from app.engineering_data.section_property_intake import (  # noqa: E402
    SECTION_PROPERTY_FIELDS,
)

SECTION = "230X75PFC"
PROJECT = "11111111-2222-4333-8444-555555555555"
DOCUMENT = "doc-055x"
DRAWING = "drawing-055x"
SOURCE_HASH = "a" * 64

#: EXPLICITLY SYNTHETIC. Never the real properties of 230X75PFC.
SYNTHETIC_VALUES = {
    "depth_mm": 230.0,
    "flange_width_mm": 75.0,
    "flange_thickness_mm": 12.0,
    "web_thickness_mm": 6.5,
    "unit_weight_kg_per_m": 25.3,
}


def _section_record(**overrides):
    record = {
        "designation": SECTION,
        "family": "PFC",
        **SYNTHETIC_VALUES,
        "provenance": {
            "catalogue_or_record": "SYNTHETIC TEST CATALOGUE (not a real catalogue)",
            "source_reference": "synthetic fixture page",
            "source_page": 1,
            "approval_status": "AUTHORITATIVE_CATALOGUE",
            "revision": "SYNTHETIC-TEST-REV",
            "value_sources": {
                name: "CATALOGUE_STATED" for name in SECTION_PROPERTY_FIELDS},
        },
    }
    record.update(overrides)
    return record


def _plate(mark):
    return {
        "mark": mark, "length_x_mm": 120.0, "width_y_mm": 80.0,
        "thickness_z_mm": 10.0,
        "placement": {
            "x_mm": 0.0, "y_mm": 0.0, "z_mm": 0.0,
            "rotation_x_deg": 0.0, "rotation_y_deg": 0.0, "rotation_z_deg": 0.0,
        },
    }


def _joint(**overrides):
    record = {
        "connection_type": "WELDED",
        "joint_type": "T_JOINT_90",
        "base_plate": _plate("PL-BASE-SYNTHETIC"),
        "web_plate": _plate("PL-WEB-SYNTHETIC"),
        "base_mating_surface": "SYNTHETIC base top face",
        "web_mating_surface": "SYNTHETIC web end face",
        "weld_side": "BOTH", "weld_type": "FILLET", "weld_size_mm": 6.0,
        "size_basis": "LEG", "fillet_angle_deg": 90.0,
        "run_start_x_mm": 0.0, "run_end_x_mm": 120.0,
        "provenance": {name: "HUMAN_REVIEWED" for name in WELDED_JOINT_REQUIRED_FIELDS},
    }
    record.update(overrides)
    return record


def _supporting(**overrides):
    evidence = {
        "member_placements": {
            "BM-BASE": {"x_mm": 0.0}, "BM-WEB": {"x_mm": 120.0}},
        "frame_reference": "SYNTHETIC-FRAME-A",
        "mating_surfaces": {
            "base": "SYNTHETIC base top face", "web": "SYNTHETIC web end face"},
        "attachment_location": {"x_mm": 10.0, "y_mm": 20.0},
        "source_pages": [1],
        "document_page_count": 45,
    }
    evidence.update(overrides)
    return evidence


def _approval(**overrides):
    values = {
        "decision": "APPROVED",
        "reviewer": "SYNTHETIC REVIEWER (test fixture)",
        "reviewed_at": "2026-10-29",
        "evidence": "SYNTHETIC review record",
        "source_pages": (1,),
    }
    values.update(overrides)
    return WeldedReviewDecision(**values)


def _source_document(**overrides):
    values = {
        "document_id": DOCUMENT,
        "project_id": PROJECT,
        "drawing_id": DRAWING,
        "drawing_number": "055X",
        "revision": "2",
        "page_count": 45,
        "content_sha256": SOURCE_HASH,
    }
    values.update(overrides)
    return values


def _ledger(*, section=True, welded=True):
    ledger = EvidenceIntakeLedger()
    if section:
        ledger.record_section_properties(_section_record(), synthetic=True)
    if welded:
        ledger.record_welded_joint(
            _joint(), supporting_evidence=_supporting(),
            review_decision=_approval(), synthetic=True)
    return ledger


def _bundle(**overrides):
    values = {
        "synthetic": True,
        "source_document": _source_document(),
        "section_evidence": _section_record(),
        "welded_evidence": _joint(),
        "supporting_evidence": _supporting(),
        "review_decision": _approval().as_mapping(),
    }
    values.update(overrides)
    return new_bundle(**values)


def _resaved(raw: bytes, mutate) -> bytes:
    """Parse a bundle, apply `mutate`, re-seal so the digest still matches.

    Canonicalises WITHOUT `serialize_bundle`, because that function validates: a
    test about an unsupported version or an unknown field must reach the LOADER's
    refusal, not fail while it is being written.
    """
    payload = json.loads(raw.decode("utf-8"))
    mutate(payload)
    return json.dumps(
        seal_bundle(payload), sort_keys=True, separators=(",", ":"),
        ensure_ascii=False,
    ).encode("utf-8")


# ======================================================================================
# A. EXPORT, SERIALISE, RELOAD
# ======================================================================================
class TestRoundTrip:
    def test_export_serialise_reload_preserves_every_evidence_field(self):
        exported = export_bundle_from_ledger(
            _ledger(), source_document=_source_document())
        loaded = load_bundle(serialize_bundle(exported))

        assert loaded.payload["schema"] == BUNDLE_SCHEMA
        assert loaded.payload["version"] == BUNDLE_VERSION
        assert loaded.synthetic is True
        assert loaded.source_document == _source_document()
        assert loaded.section_evidence == _section_record()
        assert loaded.welded_evidence == _joint()
        assert loaded.supporting_evidence == _supporting()
        assert loaded.review_decision == _approval().as_mapping()
        assert loaded.section_state == BUNDLE_STATE_ACCEPTED
        assert loaded.welded_state == BUNDLE_STATE_ACCEPTED

    def test_a_saved_bundle_reloads_from_a_local_file(self, tmp_path):
        exported = _bundle()
        path = save_bundle(exported, tmp_path / "a006-bundle.json")
        assert path.is_file()
        loaded = load_bundle_file(path)
        assert loaded.digest == exported["integrity"]["digest"]
        assert loaded.section_evidence == _section_record()

    def test_two_serialisations_are_byte_identical(self):
        exported = _bundle()
        first = serialize_bundle(exported)
        second = serialize_bundle(exported)
        assert first == second
        # And a re-export from the same ledger is identical too.
        reexported = export_bundle_from_ledger(
            _ledger(), source_document=_source_document())
        assert serialize_bundle(reexported) == first

    def test_the_digest_is_integrity_only_and_authenticity_is_not_claimed(self):
        exported = _bundle()
        integrity = exported["integrity"]
        assert integrity["algorithm"] == "sha256"
        assert integrity["meaning"] == "BUNDLE_INTEGRITY_ONLY"
        assert integrity["authenticity"] == "NOT_VERIFIED"
        assert integrity["scope"] == "BUNDLE_CONTENT_EXCLUDING_INTEGRITY"
        text = dry_run_bundle(exported).as_text()
        assert "BUNDLE_INTEGRITY_ONLY" in text
        assert "NOT_VERIFIED" in text
        assert "does NOT authenticate the engineering source" in text


# ======================================================================================
# B. TAMPERING, MALFORMED INPUT AND VERSIONS
# ======================================================================================
class TestRefusals:
    def test_a_changed_value_is_refused_by_the_digest(self):
        raw = serialize_bundle(_bundle())
        payload = json.loads(raw.decode("utf-8"))
        payload["section_properties"]["evidence"]["unit_weight_kg_per_m"] = 99.9
        with pytest.raises(EvidenceBundleRefused) as refused:
            load_bundle(payload)
        assert refused.value.code == bundle_module.BUNDLE_REFUSAL_DIGEST_MISMATCH

    def test_a_truncated_file_is_refused(self):
        raw = serialize_bundle(_bundle())
        with pytest.raises(EvidenceBundleRefused) as refused:
            load_bundle(raw[: len(raw) // 2])
        assert refused.value.code == bundle_module.BUNDLE_REFUSAL_MALFORMED

    def test_duplicate_json_keys_are_refused(self):
        raw = serialize_bundle(_bundle()).decode("utf-8")
        tampered = raw.replace(
            f'"schema":"{BUNDLE_SCHEMA}"',
            f'"schema":"{BUNDLE_SCHEMA}","schema":"{BUNDLE_SCHEMA}"', 1)
        with pytest.raises(EvidenceBundleRefused) as refused:
            load_bundle(tampered)
        assert refused.value.code == bundle_module.BUNDLE_REFUSAL_MALFORMED

    def test_an_unsupported_version_is_refused(self):
        raw = _resaved(
            serialize_bundle(_bundle()), lambda p: p.__setitem__("version", 2))
        with pytest.raises(EvidenceBundleRefused) as refused:
            load_bundle(raw)
        assert refused.value.code == bundle_module.BUNDLE_REFUSAL_VERSION_UNSUPPORTED

    def test_a_non_numeric_version_is_refused(self):
        raw = _resaved(
            serialize_bundle(_bundle()), lambda p: p.__setitem__("version", "1"))
        with pytest.raises(EvidenceBundleRefused) as refused:
            load_bundle(raw)
        assert refused.value.code == bundle_module.BUNDLE_REFUSAL_VERSION_MALFORMED

    def test_an_unknown_schema_is_refused(self):
        raw = _resaved(
            serialize_bundle(_bundle()), lambda p: p.__setitem__("schema", "other"))
        with pytest.raises(EvidenceBundleRefused) as refused:
            load_bundle(raw)
        assert refused.value.code == bundle_module.BUNDLE_REFUSAL_SCHEMA_UNRECOGNIZED

    def test_an_unknown_top_level_field_is_refused(self):
        raw = _resaved(
            serialize_bundle(_bundle()),
            lambda p: p.__setitem__("unexpected", True))
        with pytest.raises(EvidenceBundleRefused) as refused:
            load_bundle(raw)
        assert refused.value.code == bundle_module.BUNDLE_REFUSAL_FIELD_UNKNOWN

    def test_a_missing_required_field_is_refused(self):
        raw = _resaved(
            serialize_bundle(_bundle()), lambda p: p.pop("synthetic"))
        with pytest.raises(EvidenceBundleRefused) as refused:
            load_bundle(raw)
        assert refused.value.code == bundle_module.BUNDLE_REFUSAL_FIELD_MISSING

    def test_an_unknown_declared_state_is_refused(self):
        def mutate(payload):
            payload["section_properties"]["declared_state"] = "PROBABLY"

        with pytest.raises(EvidenceBundleRefused) as refused:
            load_bundle(_resaved(serialize_bundle(_bundle()), mutate))
        assert refused.value.code == bundle_module.BUNDLE_REFUSAL_STATE_UNKNOWN

    def test_claiming_authenticity_is_refused(self):
        payload = json.loads(serialize_bundle(_bundle()).decode("utf-8"))
        payload["integrity"]["authenticity"] = "VERIFIED"
        with pytest.raises(EvidenceBundleRefused) as refused:
            load_bundle(payload)
        assert refused.value.code == bundle_module.BUNDLE_REFUSAL_INTEGRITY_INVALID

    def test_a_declared_state_that_disagrees_with_the_validators_is_never_accepted(self):
        def mutate(payload):
            payload["section_properties"]["declared_state"] = BUNDLE_STATE_ACCEPTED

        bundle = load_bundle(_resaved(
            serialize_bundle(
                _bundle(section_evidence=None, welded_evidence=None,
                        supporting_evidence=None, review_decision=None)),
            mutate))
        run = dry_run_bundle(bundle)
        assert run.declared_state_findings
        assert "DECLARED_STATE_MISMATCH" in run.declared_state_findings[0]
        assert run.accepted == ()


# ======================================================================================
# C. SECTION EVIDENCE THROUGH THE EXISTING VALIDATORS AND MATCHER
# ======================================================================================
class TestSectionEvidence:
    def test_valid_synthetic_evidence_reaches_the_existing_matcher(self):
        run = dry_run_bundle(_bundle())
        assert run.section_admission.status == "ACCEPTED"
        assert run.section_state == BUNDLE_STATE_ACCEPTED
        assert run.matcher_row is not None
        assert run.matcher_row["name"] == SECTION
        assert run.matcher_row["weight_per_metre"] == 25.3
        assert run.matcher_row["intake_synthetic"] is True

    def test_incomplete_evidence_is_pending_and_leaves_the_catalogue_unchanged(self):
        record = _section_record()
        for name in ("flange_thickness_mm", "web_thickness_mm",
                     "unit_weight_kg_per_m"):
            record.pop(name)
        before = dict(CATALOGUE)
        run = dry_run_bundle(
            _bundle(section_evidence=record, welded_evidence=None,
                    supporting_evidence=None, review_decision=None))
        assert run.section_admission.status == "INCOMPLETE"
        assert run.section_state == BUNDLE_STATE_INCOMPLETE
        assert run.matcher_row is None
        assert run.pending
        assert dict(CATALOGUE) == before
        assert SECTION not in CATALOGUE

    def test_a_contradictory_depth_is_rejected(self):
        run = dry_run_bundle(
            _bundle(section_evidence=_section_record(depth_mm=240.0)))
        assert run.section_admission.status == "REJECTED"
        assert run.section_state == BUNDLE_STATE_REJECTED
        assert run.rejected

    def test_missing_provenance_is_incomplete_not_accepted(self):
        record = _section_record()
        record.pop("provenance")
        run = dry_run_bundle(_bundle(section_evidence=record))
        assert run.section_admission.status == "INCOMPLETE"
        assert any("provenance" in item for item in run.section_admission.missing)
        assert not any(item.startswith("section") for item in run.accepted)

    def test_a_contradictory_provenance_label_is_rejected(self):
        record = _section_record()
        record["provenance"] = dict(record["provenance"])
        record["provenance"]["value_sources"] = {
            name: "MADE_UP" for name in SECTION_PROPERTY_FIELDS}
        run = dry_run_bundle(_bundle(section_evidence=record))
        assert run.section_admission.status == "REJECTED"
        assert any("unknown label" in item
                   for item in run.section_admission.contradictions)

    def test_a_conflict_with_the_supplied_catalogue_blocks_without_mutation(self):
        supplied = {
            SECTION: {
                "name": SECTION, "family": "PFC",
                "depth": 240.0, "flange_width": 75.0,
                "flange_thickness": 12.0, "web_thickness": 6.5,
                "weight_per_metre": 25.3,
            },
        }
        before = {name: dict(row) for name, row in supplied.items()}
        run = dry_run_bundle(_bundle(), catalogue=supplied)
        assert run.catalogue_conflict is not None
        assert run.matcher_row is None
        assert {name: dict(row) for name, row in supplied.items()} == before


# ======================================================================================
# D. WELDED EVIDENCE AND THE HUMAN DECISION
# ======================================================================================
class TestWeldedEvidence:
    def test_no_review_decision_is_pending_never_accepted(self):
        run = dry_run_bundle(_bundle(review_decision=None))
        assert run.welded_record.status == INTAKE_STATUS_REVIEWER_REQUIRED
        assert run.welded_state == BUNDLE_STATE_PENDING
        assert not any("welded joint: the definition" in item for item in run.accepted)
        assert run.pending

    def test_a_pending_reviewer_decision_is_never_approval(self):
        run = dry_run_bundle(_bundle(
            review_decision=_approval(
                decision="PENDING", reviewer=None, reviewed_at=None,
                evidence=None).as_mapping()))
        assert run.welded_state == BUNDLE_STATE_PENDING
        assert run.review_approved is False

    def test_a_complete_approved_synthetic_record_passes_the_existing_validator(self):
        run = dry_run_bundle(_bundle())
        assert run.welded_record.status == INTAKE_STATUS_ACCEPTED
        assert run.welded_state == BUNDLE_STATE_ACCEPTED
        assert any(item.startswith("welded joint:") for item in run.accepted)
        # The dry run itself still approves nothing.
        assert run.review_approved is False
        assert run.persisted is False

    def test_missing_attachment_location_is_incomplete(self):
        evidence = _supporting()
        evidence.pop("attachment_location")
        run = dry_run_bundle(_bundle(supporting_evidence=evidence))
        assert run.welded_record.status == INTAKE_STATUS_INCOMPLETE
        assert run.welded_state == BUNDLE_STATE_INCOMPLETE
        assert any("attachment_location" in item
                   for item in run.welded_record.missing)

    def test_five_member_evidence_is_blocked_not_implemented(self):
        evidence = _supporting(member_placements={
            f"M{index}": {"x_mm": float(index)} for index in range(5)})
        run = dry_run_bundle(_bundle(supporting_evidence=evidence))
        assert run.welded_record.status == INTAKE_STATUS_BLOCKED_UNSUPPORTED_TOPOLOGY
        assert run.welded_state == BUNDLE_STATE_BLOCKED
        assert run.blocked
        assert not any("welded joint: the definition" in item for item in run.accepted)


# ======================================================================================
# E. SOURCE IDENTITY AND PAGE BOUNDS
# ======================================================================================
class TestSourceIdentity:
    def test_a_page_outside_the_document_is_blocked(self):
        record = _section_record()
        record["provenance"] = dict(record["provenance"], source_page=46)
        run = dry_run_bundle(_bundle(
            section_evidence=record,
            source_document=_source_document(page_count=45)))
        assert run.source_identity_failure is not None
        assert "REVIEWED_SOURCE_PAGE_OUT_OF_RANGE" in run.source_identity_failure
        assert run.blocked

    def test_an_unproven_page_count_is_blocked_when_a_page_is_cited(self):
        run = dry_run_bundle(_bundle(
            source_document=_source_document(page_count=None)))
        assert run.source_identity_failure is not None
        assert "REVIEWED_SOURCE_PAGE_COUNT_UNPROVEN" in run.source_identity_failure

    def test_an_unscoped_bundle_fabricates_no_document_id(self):
        run = dry_run_bundle(_bundle(
            source_document={
                "document_id": None, "project_id": None, "drawing_id": None,
                "drawing_number": None, "revision": None, "page_count": None,
                "content_sha256": None,
            }))
        assert run.source_identity_failure is None
        assert "UNSCOPED" in run.source_identity_statement
        assert "no document id was fabricated" in run.source_identity_statement

    def test_a_malformed_source_hash_is_refused_at_build(self):
        with pytest.raises(EvidenceBundleRefused) as refused:
            new_bundle(
                synthetic=True, source_document=_source_document(
                    content_sha256="not-a-hash"),
                section_evidence=_section_record())
        assert refused.value.code == bundle_module.BUNDLE_REFUSAL_MALFORMED


# ======================================================================================
# F. A006 REMAINS BLOCKED, AND DRY RUNS WRITE NOTHING
# ======================================================================================
class TestA006StaysBlocked:
    def test_the_template_bundle_declares_missing_and_stays_pilot_blocked(self):
        template = empty_a006_bundle()
        assert template["synthetic"] is True
        assert template["template"] is True
        assert template["section_properties"]["declared_state"] == BUNDLE_STATE_MISSING
        assert template["welded_joint"]["declared_state"] == BUNDLE_STATE_MISSING
        assert any("TEMPLATE" in note for note in template["notes"])

        run = dry_run_bundle(template)
        assert run.missing
        assert run.section_state == BUNDLE_STATE_MISSING
        assert run.welded_state == BUNDLE_STATE_MISSING
        assert run.readiness.status == "PILOT_BLOCKED"
        assert run.readiness.fabrication_ready is False
        assert run.matcher_row is None
        assert "Template: YES" in run.as_text()

    def test_even_accepted_synthetic_evidence_never_makes_a006_ready(self):
        run = dry_run_bundle(_bundle())
        assert run.accepted
        assert run.readiness.status == "PILOT_BLOCKED"
        assert run.fabrication_ready is False
        assert run.persisted is False
        assert run.review_approved is False

    def test_a_dry_run_does_not_mutate_the_catalogue_or_write_a_file(self, tmp_path):
        before = dict(CATALOGUE)
        directory = tmp_path / "no-writes"
        directory.mkdir()
        assert list(directory.iterdir()) == []
        dry_run_bundle(_bundle())
        assert dict(CATALOGUE) == before
        assert SECTION not in CATALOGUE
        assert list(directory.iterdir()) == []

    def test_the_report_states_that_nothing_was_persisted_or_approved(self):
        text = dry_run_bundle(_bundle()).as_text()
        assert "DRY RUN (NO WRITES)" in text
        assert "No catalogue row was persisted" in text
        assert "No review was approved or recorded" in text
        assert "No fabrication package exists or is ready" in text
        assert "Synthetic: YES — test fixtures only" in text


# ======================================================================================
# G. EXPORT FROM A LEDGER
# ======================================================================================
class TestExportFromLedger:
    def test_the_bundle_carries_raw_evidence_not_the_admitted_payload(self):
        exported = export_bundle_from_ledger(
            _ledger(), source_document=_source_document())
        section = exported["section_properties"]["evidence"]
        # The raw record carries provenance and the supplied field names; the
        # admitted catalogue row would carry `weight_per_metre` and no provenance.
        assert "provenance" in section
        assert "unit_weight_kg_per_m" in section
        assert "weight_per_metre" not in section

    def test_the_synthetic_flag_is_derived_from_the_exported_records(self):
        exported = export_bundle_from_ledger(
            _ledger(), source_document=_source_document())
        assert exported["synthetic"] is True

    def test_mixed_synthetic_and_real_records_are_refused(self):
        ledger = EvidenceIntakeLedger()
        ledger.record_section_properties(_section_record(), synthetic=True)
        ledger.record_welded_joint(
            _joint(), supporting_evidence=_supporting(),
            review_decision=_approval(), synthetic=False)
        with pytest.raises(EvidenceBundleRefused) as refused:
            export_bundle_from_ledger(ledger, source_document=_source_document())
        assert refused.value.code == bundle_module.BUNDLE_REFUSAL_MIXED_AUTHORITY

    def test_an_ambiguous_welded_subject_is_refused(self):
        ledger = EvidenceIntakeLedger()
        ledger.record_welded_joint(
            _joint(), supporting_evidence=_supporting(),
            review_decision=_approval(), synthetic=True, subject="WELD:1")
        ledger.record_welded_joint(
            _joint(), supporting_evidence=_supporting(),
            review_decision=_approval(), synthetic=True, subject="WELD:2")
        with pytest.raises(EvidenceBundleRefused) as refused:
            export_bundle_from_ledger(ledger, source_document=_source_document())
        assert refused.value.code == bundle_module.BUNDLE_REFUSAL_SUBJECT_AMBIGUOUS
