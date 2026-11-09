"""M8E — THE VERIFIED PLACEMENT SHEET IS A RETRIEVABLE PACKAGE ARTIFACT.

WHAT THIS PROVES
================
The M8D reviewed-placement sheet is now part of the real package delivery:

  * it is written as a `REVIEWED_PLACEMENT` package view, hashed and uploaded through
    the EXISTING package drawing mechanism;
  * the package artifact's bytes and SHA-256 are the exact bytes the independent verifier
    read (the dispatch digest, the verifier digest, the view digest and the uploaded
    object digest are one value);
  * the manifest's `reviewed_placement.artifact` block identifies the drawing and reports
    its real verification state;
  * the verified sheet is recorded in the revision's stage evidence with a durable,
    revision/instance-scoped identity, so a replayed package reuses the RECORDED bytes
    instead of regenerating a different PDF;
  * an unresolved or unverified placement stores no placement artifact and blocks the
    package.

All fixtures are explicitly synthetic (the M5A TEST document). No database, Storage,
migration or Git mutation occurs; storage is the M67F double.
"""
from __future__ import annotations

import hashlib
import io
import json
from pathlib import Path
from types import SimpleNamespace

import pytest
from pypdf import PdfReader

import app.production_review_resolution as resolution
from app.production_fabrication_artifact import (
    ARTIFACT_REFUSED_SHA_MISMATCH,
    ArtifactRefused,
    upload_verified_artifact,
)
from tests.m8g_synthetic_schedule import (
    schedule_provider,
    synthetic_schedule,
)
from tests.test_real_world_m8d_placement_production_acceptance import (
    ASSEMBLY_ID,
    INSTANCE,
    OWNER,
    PROJECT,
    _drive,
    _placement_answer,
)


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _text(data: bytes) -> str:
    raw = " ".join(
        (page.extract_text() or "") for page in PdfReader(io.BytesIO(data)).pages)
    return " ".join(raw.split())


# ======================================================================================
# 1. The verified sheet is delivered as a package artifact.
# ======================================================================================
def test_the_verified_placement_sheet_is_a_retrievable_package_artifact(
        monkeypatch, tmp_path):
    outcome, workflow, package_id, store, claim, artifacts = _drive(
        monkeypatch, tmp_path)
    response = outcome.to_response()
    placement = response["placement"]

    assert placement["complete"] is True
    assert placement["verification_status"] == "VERIFIED"
    assert placement["artifact_sha256"] is not None
    assert len(placement["artifact_sha256"]) == 64
    assert placement["durable_path"] is not None

    durable_bytes = artifacts.storage_object.objects[placement["durable_path"]]
    assert _sha(durable_bytes) == placement["artifact_sha256"]
    assert durable_bytes.startswith(b"%PDF-")
    text = _text(durable_bytes)
    for label in ("MEMBER M1 #1", "MEMBER P1 #1", "PLATE P1 #1"):
        assert label in text
    assert "NO SOURCE COORDINATE OR ORIENTATION EXISTS" in text
    assert "NOT ENGINEERING APPROVAL; NOT FABRICATION-READY" in text

    package = response["package"]
    assert package["status"] == "READY"
    assert package["delivery_status"] == "COMPLETE"
    block = package["manifest"]["reviewed_placement"]
    artifact = block["artifact"]
    assert artifact["artifact_sha256"] == placement["artifact_sha256"]
    assert artifact["verification_status"] == "VERIFIED"
    assert artifact["drawing_number"] == placement["drawing_number"]
    assert artifact["filename"] == artifact["drawing_number"] + ".pdf"

    # The package view is delivered through the existing package-drawing path.
    deliveries = [
        entry for entry in package["artifacts"]
        if entry["drawing_number"] == artifact["drawing_number"]]
    assert len(deliveries) == 1
    delivery = deliveries[0]
    assert delivery["uploaded"] is True
    assert delivery["failure"] is None
    assert delivery["sha256"] == placement["artifact_sha256"]
    uploaded = artifacts.storage_object.objects[delivery["durable_path"]]
    assert uploaded == durable_bytes

    # No local path reaches the wire.
    rendered = json.dumps(response)
    assert str(tmp_path) not in rendered
    assert "placement-sheets" not in rendered


# ======================================================================================
# 2. The stage evidence records the durable identity for reconstruction.
# ======================================================================================
def test_the_revision_records_the_placement_artifact_identity(monkeypatch, tmp_path):
    outcome, workflow, package_id, store, claim, artifacts = _drive(
        monkeypatch, tmp_path)
    stage_evidence = store.recorded_kwargs[-1]["stage_evidence"]
    entry = stage_evidence[package_id]["placement_artifact"]
    assert entry["artifact_kind"] == "REVIEWED_PLACEMENT"
    assert entry["assembly_id"] == ASSEMBLY_ID
    assert entry["review_package_id"] == package_id
    assert entry["review_revision"] == 1
    assert entry["sha256"] == outcome.placement["artifact_sha256"]
    assert entry["durable_path"] == outcome.placement["durable_path"]
    assert entry["verification_status"] == "VERIFIED"
    assert entry["drawing_number"] == outcome.placement["drawing_number"]


def test_a_recorded_placement_artifact_is_reused_byte_for_byte(
        monkeypatch, tmp_path):
    outcome, workflow, package_id, store, claim, artifacts = _drive(
        monkeypatch, tmp_path)
    entry = store.recorded_kwargs[-1]["stage_evidence"][package_id][
        "placement_artifact"]
    stored = artifacts.storage_object.objects[entry["durable_path"]]
    local = tmp_path / "reconstructed-placement.pdf"
    local.write_bytes(stored)

    monkeypatch.setattr(
        resolution, "download_connection_artifact",
        lambda **kwargs: (local, _sha(stored)))
    monkeypatch.setattr(
        resolution, "assembly_schedule_for_project",
        schedule_provider({ASSEMBLY_ID: synthetic_schedule(
            ASSEMBLY_ID, ("M1", "P1"))}))
    resolved = SimpleNamespace(connection_records=(
        SimpleNamespace(recorded_stage_evidence={
            "placement_artifact": entry}),))
    view = resolution._recorded_placement_view(
        resolved, index=0, project_id=PROJECT, package_id=package_id,
        user_id=OWNER, working_root=tmp_path, artifact_client=None)
    assert view is not None
    assert view.pdf_bytes == stored
    assert view.drawing_number == entry["drawing_number"]
    assert view.source_document_sha256 == entry["source_document_sha256"]
    assert view.artifact_kind == "REVIEWED_PLACEMENT"


def test_a_tampered_recorded_artifact_is_not_reused(monkeypatch, tmp_path):
    outcome, workflow, package_id, store, claim, artifacts = _drive(
        monkeypatch, tmp_path)
    entry = store.recorded_kwargs[-1]["stage_evidence"][package_id][
        "placement_artifact"]
    local = tmp_path / "tampered-placement.pdf"
    local.write_bytes(b"%PDF-1.4 tampered, not the verified bytes")
    monkeypatch.setattr(
        resolution, "download_connection_artifact",
        lambda **kwargs: (local, entry["sha256"]))
    monkeypatch.setattr(
        resolution, "assembly_schedule_for_project",
        schedule_provider({ASSEMBLY_ID: synthetic_schedule(
            ASSEMBLY_ID, ("M1", "P1"))}))
    resolved = SimpleNamespace(connection_records=(
        SimpleNamespace(recorded_stage_evidence={
            "placement_artifact": entry}),))
    assert resolution._recorded_placement_view(
        resolved, index=0, project_id=PROJECT, package_id=package_id,
        user_id=OWNER, working_root=tmp_path, artifact_client=None) is None


# ======================================================================================
# 3. Failed completeness / verification stores no placement artifact.
# ======================================================================================
def test_unresolved_placements_store_no_package_artifact(monkeypatch, tmp_path):
    outcome, workflow, package_id, store, claim, artifacts = _drive(
        monkeypatch, tmp_path, answer=_placement_answer(unresolved=True))
    assert outcome.placement["complete"] is False
    assert outcome.placement["artifact_sha256"] is None
    assert outcome.placement["durable_path"] is None
    assert outcome.to_response()["package"]["status"] == "BLOCKED"
    assert not any(
        "-placement/fabrication.pdf" in path
        for path in artifacts.storage_object.objects)


def test_a_tampered_sheet_never_becomes_a_package_artifact(monkeypatch, tmp_path):
    real_dispatch = resolution.dispatch_reviewed_placement_drawing

    def tampering_dispatch(assembly, output_dir, **kwargs):
        dispatch = real_dispatch(assembly, output_dir, **kwargs)
        sheet = dispatch.generated_files[0]
        sheet.write_bytes(sheet.read_bytes() + b"\n% M8E TAMPER\n")
        return dispatch

    monkeypatch.setattr(
        resolution, "dispatch_reviewed_placement_drawing", tampering_dispatch)
    outcome, workflow, package_id, store, claim, artifacts = _drive(
        monkeypatch, tmp_path)
    assert outcome.placement["complete"] is False
    assert any("PLACEMENT_DRAWING_NOT_VERIFIED" in problem
               for problem in outcome.placement["problems"])
    assert outcome.placement["artifact_sha256"] is None
    assert outcome.to_response()["package"]["status"] == "BLOCKED"
    assert not any(
        "-placement/fabrication.pdf" in path
        for path in artifacts.storage_object.objects)


def test_missing_occurrence_stores_no_package_artifact(monkeypatch, tmp_path):
    answer = _placement_answer()
    answer["components"] = [
        component for component in answer["components"]
        if component["component_id"] != "PLATE:P1"]
    outcome, workflow, package_id, store, claim, artifacts = _drive(
        monkeypatch, tmp_path, answer=answer)
    assert outcome.placement["complete"] is False
    assert outcome.placement["artifact_sha256"] is None
    assert outcome.to_response()["package"]["status"] == "BLOCKED"
    assert not any(
        "-placement/fabrication.pdf" in path
        for path in artifacts.storage_object.objects)


# ======================================================================================
# 4. The upload seam refuses bytes that do not match the verified digest.
# ======================================================================================
def test_the_upload_seam_refuses_a_digest_mismatch_before_storage():
    artifacts = type("A", (), {
        "storage_object": type("S", (), {"uploads": [], "objects": {}})(),
    })()
    content = b"%PDF-1.4 not the verified bytes"
    with pytest.raises(ArtifactRefused) as refused:
        upload_verified_artifact(
            user_id=OWNER, project_id=PROJECT, connection_id="placement-test",
            content=content, verification_status="VERIFIED",
            client=artifacts, expected_sha256="0" * 64)
    assert refused.value.code == ARTIFACT_REFUSED_SHA_MISMATCH
    assert artifacts.storage_object.uploads == []
