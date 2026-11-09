"""M1.56H2 — SARSFIELD DETAIL 32 HUMAN-REVIEWED EVIDENCE.

The real S401 page 12 Detail 32/S102 region is used throughout.  The tests distinguish:

  * REAL evidence — the page/crop hashes re-derived from the registered structural PDF;
  * AWAITING REVIEW — the four visible facts have no genuine human confirmation;
  * SYNTHETIC MECHANICS — a clearly labelled test-only reviewer exercises the binding
    path, and is never reported as real confirmation.

No test writes a reviewer identity, timestamp or approval into the review artifact.
"""
from __future__ import annotations

import dataclasses
import hashlib
import json
import os
from pathlib import Path

os.environ.setdefault("SUPABASE_URL", "https://detail32-review.test.supabase.co")
os.environ.setdefault(
    "SUPABASE_SERVICE_ROLE_KEY", "detail32-review-placeholder-not-a-credential")

import pytest  # noqa: E402

from app.accuracy.sarsfield_regions import (  # noqa: E402
    DETAIL_32_FACTS,
    DETAIL_32_REGION,
    DETAIL_32_REVIEWED_REGIONS,
    REVIEWED_REGIONS,
    SOURCE_PDF_SHA256,
)
from app.cad_engine.a006_source_registry import (  # noqa: E402
    DEFAULT_SOURCE_REGISTRY,
    STRUCTURAL_DESIGN_SOURCE_ID,
)
from app.cad_engine.component_evidence import (  # noqa: E402
    GATE_A_VALID,
    GATE_B_INSUFFICIENT,
    GATE_C_REVIEW_ALLOWED_INCOMPLETE,
    GATE_D_FABRICATION_REFUSED,
    PAGE_OBSERVATION_REFUSED_CROP_IMAGE_HASH_MISMATCH,
    PAGE_OBSERVATION_REFUSED_HUMAN_CONFIRMATION,
    PAGE_OBSERVATION_REFUSED_PAGE_IMAGE_HASH_MISMATCH,
    PAGE_OBSERVATION_REFUSED_RECORD_CHANGED,
    PAGE_OBSERVATION_REFUSED_SOURCE_HASH_MISMATCH,
    PAGE_OBSERVATION_REFUSED_SYNTHETIC_NOT_OPERATIONAL,
    PAGE_VERIFICATION_AWAITING_REVIEW,
    PAGE_VERIFICATION_REFUSED,
    REVIEW_HUMAN_CONFIRMED,
    TypedObservationValue,
    VALUE_STRING,
    as_synthetic_page_observation,
    assess_fabrication_ready,
    assess_geometry,
    assess_review_drawing,
    d32_evidence,
    require_operational_fabrication_ready,
    require_operational_page_observation,
    sarsfield_structural_d32_admitted,
    validate_evidence,
    validate_page_observation,
    verify_page_observation,
)
from scripts.detail32_review import (  # noqa: E402
    D32_FACT_ORDER,
    D32_FIELD_BINDINGS,
    DETAIL32_REFUSED_DECISION,
    DETAIL32_REFUSED_EVIDENCE,
    DETAIL32_REFUSED_REVIEW_RECORD,
    DETAIL32_STATUS_AWAITING_REVIEW,
    DETAIL32_STATUS_BOUND,
    DETAIL32_STATUS_REJECTED,
    Detail32ReviewRefused,
    bind_detail32_observations,
    build_detail32_review_pack,
    build_detail32_observations,
    detail32_admitted_observations,
    record_detail32_review_decision,
    write_detail32_review_pack,
)
from app.drawing_reading.source_document import (  # noqa: E402
    source_document_sha256_of_bytes,
)

SOURCE_ROOT_ENV = "STEELSPEC_SARSFIELD_SOURCE_DIR"
_STRUCTURAL_NAME = "38958_60 Sarsfield Structural drawings.pdf"


def _candidate_roots() -> tuple[Path, ...]:
    roots: list[Path] = []
    env = os.environ.get(SOURCE_ROOT_ENV)
    if env:
        roots.append(Path(env).expanduser())
    roots.extend((
        Path("/Users/chad/Downloads/Blair docs/60 Sarsfield"),
        Path.home() / "Downloads" / "Blair docs" / "60 Sarsfield",
    ))
    return tuple(roots)


def _registered_bytes() -> bytes:
    registered = DEFAULT_SOURCE_REGISTRY.by_id(STRUCTURAL_DESIGN_SOURCE_ID)
    assert registered is not None
    for root in _candidate_roots():
        path = root / _STRUCTURAL_NAME
        if not path.exists():
            continue
        data = path.read_bytes()
        if source_document_sha256_of_bytes(data) != registered.content_sha256:
            pytest.skip(
                f"{path} does not hash to the registered structural source identity")
        return data
    pytest.skip(
        f"the real registered structural source is not available locally; set "
        f"{SOURCE_ROOT_ENV} to the directory containing the Sarsfield sources")


@pytest.fixture(scope="module")
def structural_pdf() -> bytes:
    return _registered_bytes()


@pytest.fixture(scope="module")
def admitted_observations(structural_pdf):
    return detail32_admitted_observations(structural_pdf)


def _with_source(observation, **changes):
    field_source = dataclasses.replace(observation.source.field_source, **changes)
    source = dataclasses.replace(observation.source, field_source=field_source)
    return dataclasses.replace(observation, admission=None, source=source)


def _readmit(observation, **changes):
    from app.cad_engine.component_evidence import admit_page_observation

    return admit_page_observation(
        dataclasses.replace(observation, admission=None, **changes))


def _test_review_record(reviewer: str = "TEST-REVIEWER-NOT-A-REAL-APPROVAL"):
    """A clearly synthetic record used ONLY to exercise mechanics; never real evidence."""
    return {
        "reviewer": reviewer,
        "recorded_at": "2026-11-03T00:00:00+00:00",
        "review_revision": 1,
    }


def _confirm_all(observations, review_record=None):
    record = review_record or _test_review_record()
    return tuple(
        record_detail32_review_decision(
            f"M1.56H2-D32-T{index:02d}",
            observation.observation_id,
            "CONFIRM",
            record,
            reviewer_role="TEST FIXTURE — NOT A REAL APPROVAL",
            review_reference="TEST-REVIEW-ONLY",
        )
        for index, observation in enumerate(observations, start=1)
    )


# ======================================================================================
# 1. The Detail 32 region and the real page/crop evidence
# ======================================================================================
def test_detail32_region_is_pinned_to_the_real_s401_page_and_keeps_7lk_intact():
    assert DETAIL_32_REGION.label == "detail_32"
    assert DETAIL_32_REGION.page_number == 12
    assert DETAIL_32_REGION.rectangle == (0.48, 0.55, 0.68, 0.72)
    assert "S401" in DETAIL_32_REGION.citation
    assert "DETAIL 32 / 1:10 / S102" in DETAIL_32_REGION.citation
    assert [fact.token for fact in DETAIL_32_FACTS] == [
        "150x80x6 CLEAT",
        "2 - M20 8.8/S BOLTS",
        "200UB30",
        "200 PFC",
    ]
    assert tuple(DETAIL_32_REVIEWED_REGIONS) == (DETAIL_32_REGION,)
    # Adding Detail 32 does not change the completed Stage 7L-K three-region audit set.
    assert [(r.label, r.page_number, r.rectangle) for r in REVIEWED_REGIONS] == [
        ("schedule_c1", 3, (0.2189, 0.6755, 0.3156, 0.7290)),
        ("detail_30", 12, (0.2084, 0.4640, 0.3775, 0.7150)),
        ("neighbour", 12, (0.2114, 0.7160, 0.3699, 0.8978)),
    ]
    for expectation in DETAIL_32_REGION.expectations:
        assert expectation.page == 12
        assert str(DETAIL_32_REGION.rectangle) in expectation.source


def test_review_pack_records_the_real_page_and_crop_and_awaits_review(
    structural_pdf, tmp_path,
):
    files = write_detail32_review_pack(structural_pdf, tmp_path)
    payload = json.loads(files["review_pack"].read_text(encoding="utf-8"))
    assert payload["schema"] == "steelspec-detail32-review-1"
    assert payload["status"] == DETAIL32_STATUS_AWAITING_REVIEW
    assert payload["human_confirmation"] is None
    assert payload["source"]["source_id"] == STRUCTURAL_DESIGN_SOURCE_ID
    assert payload["source"]["document_sha256"] == SOURCE_PDF_SHA256
    assert payload["drawing"] == {
        "drawing_number": "S401",
        "page_number": 12,
        "revision": "E",
        "detail_reference": "32/S102",
    }
    assert payload["region"]["label"] == "detail_32"
    assert payload["region"]["rectangle"] == [0.48, 0.55, 0.68, 0.72]
    assert len(payload["tasks"]) == 4
    assert [task["status"] for task in payload["tasks"]] == ["OPEN"] * 4
    assert all(task["resolution"] is None for task in payload["tasks"])
    assert all(task["task"]["current_ai_value"] is None for task in payload["tasks"])
    assert all(
        task["task"]["allowed_choices"] == ["CONFIRM", "REJECT"]
        for task in payload["tasks"])
    assert all(
        task["visible_fact"] in D32_FIELD_BINDINGS for task in payload["tasks"])

    # The PNG artifacts are the REAL deterministic renders, and their bytes match the
    # hashes the observations and the pack record.
    page_bytes = files["page_image"].read_bytes()
    crop_bytes = files["crop_image"].read_bytes()
    assert hashlib.sha256(page_bytes).hexdigest() == payload["page_image"]["sha256"]
    assert hashlib.sha256(crop_bytes).hexdigest() == payload["crop_image"]["sha256"]
    assert payload["page_image"]["width_px"] == 2384
    assert payload["page_image"]["height_px"] == 1684
    assert payload["crop_image"]["width_px"] == 478
    assert payload["crop_image"]["height_px"] == 287
    assert payload["artifacts"] == {
        "page_image": "detail_32_page.png",
        "crop_image": "detail_32_crop.png",
    }
    assert payload["region"]["visible_facts"][0]["token"] == "150x80x6 CLEAT"


def test_each_observation_reverifies_its_page_and_crop_but_awaits_review(
    admitted_observations, structural_pdf,
):
    assert len(admitted_observations) == 4
    first = admitted_observations[0]
    for observation in admitted_observations:
        assert validate_page_observation(observation).allowed is True
        assert observation.page_image.sha256 == first.page_image.sha256
        assert observation.crop_image.sha256 == first.crop_image.sha256
        result = verify_page_observation(observation, structural_pdf)
        assert result.status == PAGE_VERIFICATION_AWAITING_REVIEW
        assert result.operational_verified is False
        assert result.document_hash_matches is True
        assert result.page_image_hash_matches is True
        assert result.crop_image_hash_matches is True
        assert result.reviewer_confirmation_valid is False
        assert result.text_observation_matches is None


def test_crop_png_is_the_reviewed_detail32_region(admitted_observations):
    crop = admitted_observations[0].crop_image
    assert crop.region == (0.48, 0.55, 0.68, 0.72)
    assert crop.pixel_rect == (
        int(0.48 * 2384), int(0.55 * 1684), int(0.68 * 2384) + 1,
        int(0.72 * 1684) + 1)
    # The exact pixel rectangle is deterministic from the region and page dimensions.
    left, top, right, bottom = crop.pixel_rect
    assert (crop.width_px, crop.height_px) == (right - left, bottom - top)


# ======================================================================================
# 2. Incorrect page, crop and source
# ======================================================================================
def test_incorrect_page_is_refused(admitted_observations, structural_pdf):
    forged = _readmit(_with_source(admitted_observations[0], page_number=13))
    result = verify_page_observation(forged, structural_pdf)
    assert result.status == PAGE_VERIFICATION_REFUSED
    assert PAGE_OBSERVATION_REFUSED_PAGE_IMAGE_HASH_MISMATCH in " ".join(result.reasons)


def test_incorrect_crop_hash_is_refused(admitted_observations, structural_pdf):
    forged = _readmit(
        admitted_observations[0],
        crop_image=dataclasses.replace(
            admitted_observations[0].crop_image, sha256="0" * 64),
    )
    result = verify_page_observation(forged, structural_pdf)
    assert result.status == PAGE_VERIFICATION_REFUSED
    assert PAGE_OBSERVATION_REFUSED_CROP_IMAGE_HASH_MISMATCH in " ".join(result.reasons)


def test_changed_source_pdf_is_refused(admitted_observations, structural_pdf):
    changed = structural_pdf[:-100]
    result = verify_page_observation(admitted_observations[0], changed)
    assert result.status == PAGE_VERIFICATION_REFUSED
    assert PAGE_OBSERVATION_REFUSED_SOURCE_HASH_MISMATCH in " ".join(result.reasons)


def test_observation_changed_after_admission_is_refused(admitted_observations):
    changed = dataclasses.replace(
        admitted_observations[0],
        observed_value=TypedObservationValue(VALUE_STRING, "FORGED FACT"),
    )
    result = validate_page_observation(changed)
    assert result.allowed is False
    assert PAGE_OBSERVATION_REFUSED_RECORD_CHANGED in " ".join(result.reasons)


# ======================================================================================
# 3. Missing, rejected and invalid reviewer evidence
# ======================================================================================
def test_no_human_confirmation_exists_and_the_pack_stays_awaiting_review(
    admitted_observations, structural_pdf,
):
    pack = build_detail32_review_pack(structural_pdf)
    assert pack.status == DETAIL32_STATUS_AWAITING_REVIEW
    assert pack.human_confirmation is None
    assert all(task.task.status == "OPEN" for task in pack.tasks)
    assert all(task.task.resolution is None for task in pack.tasks)
    binding = bind_detail32_observations(admitted_observations, [], structural_pdf)
    assert binding.status == DETAIL32_STATUS_AWAITING_REVIEW
    assert binding.bindings == ()
    assert len(binding.reasons) == 4
    with pytest.raises(Exception) as error:
        require_operational_page_observation(
            admitted_observations[0], structural_pdf)
    assert PAGE_OBSERVATION_REFUSED_HUMAN_CONFIRMATION in str(error.value)


def test_rejected_observation_prevents_any_partial_binding(
    admitted_observations, structural_pdf,
):
    decisions = list(_confirm_all(admitted_observations))
    decisions[2] = record_detail32_review_decision(
        "M1.56H2-D32-T03",
        admitted_observations[2].observation_id,
        "REJECT",
        _test_review_record(),
        reviewer_role="TEST FIXTURE — NOT A REAL APPROVAL",
        review_reference="TEST-REVIEW-ONLY",
    )
    result = bind_detail32_observations(
        admitted_observations, decisions, structural_pdf)
    assert result.status == DETAIL32_STATUS_REJECTED
    assert result.bindings == ()
    assert result.rejected_task_ids == ("M1.56H2-D32-T03",)


def test_invalid_reviewer_evidence_is_refused(
    admitted_observations,
):
    observation = admitted_observations[0]
    with pytest.raises(Detail32ReviewRefused) as error:
        record_detail32_review_decision(
            "M1.56H2-D32-T01", observation.observation_id, "CONFIRM", {},
            reviewer_role="PROJECT OWNER", review_reference="x")
    assert error.value.code == DETAIL32_REFUSED_REVIEW_RECORD
    with pytest.raises(Detail32ReviewRefused):
        record_detail32_review_decision(
            "M1.56H2-D32-T01", observation.observation_id, "CONFIRM",
            {"recorded_at": "2026-11-03T00:00:00+00:00"},
            reviewer_role="PROJECT OWNER", review_reference="x")
    with pytest.raises(Detail32ReviewRefused):
        record_detail32_review_decision(
            "M1.56H2-D32-T01", observation.observation_id, "CONFIRM",
            {"reviewer": "x", "recorded_at": "2026-11-03T00:00:00"},
            reviewer_role="PROJECT OWNER", review_reference="x")
    with pytest.raises(Detail32ReviewRefused) as error:
        record_detail32_review_decision(
            "M1.56H2-D32-T01", observation.observation_id, "MAYBE",
            _test_review_record(),
            reviewer_role="PROJECT OWNER", review_reference="x")
    assert error.value.code == DETAIL32_REFUSED_DECISION


# ======================================================================================
# 4. Mechanics with a synthetic reviewer — NEVER reported as real confirmation
# ======================================================================================
def test_synthetic_review_record_exercises_binding_mechanics_only(
    admitted_observations, structural_pdf,
):
    """A synthetic reviewer is not real confirmation; this proves the binding path only."""
    pack = build_detail32_review_pack(structural_pdf)
    assert pack.human_confirmation is None
    decisions = _confirm_all(admitted_observations)
    result = bind_detail32_observations(
        admitted_observations, decisions, structural_pdf)
    assert result.status == DETAIL32_STATUS_BOUND
    assert len(result.bindings) == 4
    assert result.d32_fabrication_status == GATE_D_FABRICATION_REFUSED
    for binding in result.bindings:
        assert binding.confirmation.reviewer_identity.startswith("TEST-REVIEWER")
        assert binding.d32_fields
        assert binding.observation_fingerprint
        assert binding.page_image_sha256
        assert binding.crop_image_sha256
    # The review artifact is NOT rewritten with the synthetic decision.
    assert pack.status == DETAIL32_STATUS_AWAITING_REVIEW
    assert pack.human_confirmation is None


# ======================================================================================
# 5. Synthetic promotion attempts
# ======================================================================================
def test_synthetic_observation_cannot_be_promoted_or_bound(structural_pdf):
    unconfirmed = build_detail32_observations(structural_pdf)[0]
    synthetic = as_synthetic_page_observation(
        unconfirmed, "SYNTHETIC-DETAIL32")
    with pytest.raises(Exception) as error:
        require_operational_page_observation(synthetic, structural_pdf)
    assert PAGE_OBSERVATION_REFUSED_SYNTHETIC_NOT_OPERATIONAL in str(error.value)
    with pytest.raises(Detail32ReviewRefused) as error:
        bind_detail32_observations(
            (synthetic,),
            (record_detail32_review_decision(
                "M1.56H2-D32-T01",
                synthetic.observation_id,
                "CONFIRM",
                _test_review_record(),
                reviewer_role="TEST FIXTURE — NOT A REAL APPROVAL",
                review_reference="TEST-REVIEW-ONLY",
            ),),
            structural_pdf,
        )
    assert error.value.code == DETAIL32_REFUSED_EVIDENCE


# ======================================================================================
# 6. D32 and the existing gates
# ======================================================================================
def test_d32_remains_gate_a_valid_geometry_insufficient_and_fabrication_refused(
    structural_pdf,
):
    record = d32_evidence()
    assert validate_evidence(record).status == GATE_A_VALID
    assert assess_geometry(record).status == GATE_B_INSUFFICIENT
    assert assess_review_drawing(record).status == GATE_C_REVIEW_ALLOWED_INCOMPLETE
    fabrication = assess_fabrication_ready(record)
    assert fabrication.status == GATE_D_FABRICATION_REFUSED
    assert fabrication.allowed is False
    with pytest.raises(Exception):
        require_operational_fabrication_ready(record)
    # Building and reviewing the Detail 32 pack changes none of that.
    build_detail32_review_pack(structural_pdf)
    assert assess_fabrication_ready(d32_evidence()).status == GATE_D_FABRICATION_REFUSED


def test_h1_structural_observation_path_is_unchanged(structural_pdf):
    observation = sarsfield_structural_d32_admitted(structural_pdf)
    result = verify_page_observation(observation, structural_pdf)
    assert result.status == PAGE_VERIFICATION_AWAITING_REVIEW
    assert result.page_image_hash_matches is True
    assert result.crop_image_hash_matches is True
