"""STAGE 51K5 — REVIEWED FABRICATION EVIDENCE BINDING.

WHAT THIS FILE PROVES
=====================
The reviewed fabrication route already has its own evidence policy (7AG artifact
verification, 7AQ package re-verification, reviewed-decision trace). This milestone adds
the ONE missing traceability binding: the SOURCE DOCUMENT's server-recorded content hash
(the J61 identity 51K3–51K4 use) is now carried on the acceptance and compared with the
source hash the reviewed artifact itself prints.

The three identities stay DISTINCT:
  * source document identity   — the server-recorded J61 content hash;
  * reviewed artifact identity — the generated drawing's own SHA-256 (7AG record);
  * independent authenticity   — never claimed; the source bytes are not re-read here.

It also proves:
  * a mismatched or missing printed source identity BLOCKS the 7AQ package;
  * a matching printed source identity is packaged READY and both hashes are recorded;
  * a changed/substituted artifact is still detected by the existing 7AG/7AQ hash checks;
  * the diagnostic A006 pilot is not a reviewed fabrication package and cannot be READY;
  * the unresolved 055X catalogue / welded-connection evidence still blocks A006.

Everything is an isolated local fixture. No production store, database, Storage, model or
credential is touched.
"""
from __future__ import annotations

import dataclasses
import hashlib
import json
from pathlib import Path

import pytest
from pypdf import PdfReader

from app.cad_engine.fabrication_package import (
    CHECK_SOURCE_DOCUMENT_IDENTITY_MATCHES_RECORDED,
    CHECK_SOURCE_SHA256_MATCHES_RECORDED,
    ISSUE_BLOCKER,
    PACKAGE_STATUS_BLOCKED,
    PACKAGE_STATUS_READY,
    build_fabrication_package,
)
from app.cad_engine.production_acceptance import accept_production_job
from app.production_shop_drawing_package import (
    CATALOGUE_SECTION_MISSING,
    CONNECTION_DRAWINGS_NOT_INCLUDED,
)
from tests.test_fabrication_package import (
    _genuine_acceptance,
    _write_minimal_pdf,
)

SOURCE_HASH = "b" * 64
OTHER_SOURCE_HASH = "c" * 64


def _lines_of(artifact_path: str) -> list[str]:
    return [
        " ".join(line.split())
        for line in (PdfReader(artifact_path).pages[0].extract_text() or "").splitlines()
        if line.strip()
    ]


def _acceptance_with_one_connection(acceptance, conn):
    """The genuine acceptance narrowed to ONE connection, with coherent projections."""
    summary = dataclasses.replace(
        acceptance.summary,
        connections_total=1,
        connections_accepted=1,
        connections_not_accepted=0,
        connections_unresolved=0,
        verified_artifacts=(conn.verified_artifact,),
    )
    return dataclasses.replace(
        acceptance,
        connections=(conn,),
        accepted_package_ids=(conn.package_id,),
        unresolved_package_ids=(),
        failed_package_ids=(),
        verified_artifacts=(conn.verified_artifact,),
        summary=summary,
    )


def _first_accepted(acceptance):
    return next(conn for conn in acceptance.connections if conn.accepted)


class TestTheAcceptanceCarriesTheServerSourceIdentity:
    def test_a_recorded_source_hash_reaches_every_accepted_connection(self, tmp_path):
        workflow, acceptance = _genuine_acceptance(tmp_path / "job")
        collection = dataclasses.replace(
            workflow.collection, source_document_sha256=SOURCE_HASH)
        workflow = dataclasses.replace(workflow, _collection=collection)
        accepted = accept_production_job(workflow)
        assert accepted.status == "ACCEPTED"
        assert accepted.connections
        for connection in accepted.connections:
            assert connection.source_document_sha256 == SOURCE_HASH

    def test_a_missing_source_hash_stays_absent(self, tmp_path):
        _, acceptance = _genuine_acceptance(tmp_path / "job")
        assert all(
            connection.source_document_sha256 is None
            for connection in acceptance.connections
        )

    def test_the_source_identity_is_distinct_from_the_artifact_digest(self, tmp_path):
        workflow, acceptance = _genuine_acceptance(tmp_path / "job")
        collection = dataclasses.replace(
            workflow.collection, source_document_sha256=SOURCE_HASH)
        workflow = dataclasses.replace(workflow, _collection=collection)
        accepted = accept_production_job(workflow)
        connection = _first_accepted(accepted)
        assert connection.sha256 is not None
        assert connection.source_document_sha256 == SOURCE_HASH
        assert connection.sha256 != connection.source_document_sha256

    def test_the_stage_acceptance_payload_records_both_identities(self, tmp_path):
        from app.production_review_resolution import _acceptance_record_payload

        workflow, _ = _genuine_acceptance(tmp_path / "job")
        collection = dataclasses.replace(
            workflow.collection, source_document_sha256=SOURCE_HASH)
        workflow = dataclasses.replace(workflow, _collection=collection)
        accepted = accept_production_job(workflow)
        connection = _first_accepted(accepted)
        payload = _acceptance_record_payload(connection)
        assert payload["source_document_sha256"] == SOURCE_HASH
        assert payload["sha256"] == connection.sha256
        assert payload["source_document_sha256"] != payload["sha256"]


class TestThePackageBindsTheArtifactToTheSourceIdentity:
    def test_a_mismatched_printed_source_identity_blocks_the_package(self, tmp_path):
        _, acceptance = _genuine_acceptance(tmp_path / "job")
        conn = dataclasses.replace(
            _first_accepted(acceptance), source_document_sha256=OTHER_SOURCE_HASH)
        out = tmp_path / "pkg"
        package = build_fabrication_package(
            _acceptance_with_one_connection(acceptance, conn), output_dir=out)
        assert package.status == PACKAGE_STATUS_BLOCKED
        codes = {
            issue.code for issue in package.issues if issue.severity == ISSUE_BLOCKER
        }
        assert CHECK_SOURCE_DOCUMENT_IDENTITY_MATCHES_RECORDED in codes
        assert not out.exists()

    def test_a_matching_printed_source_identity_is_packaged_ready(self, tmp_path):
        _, acceptance = _genuine_acceptance(tmp_path / "job")
        base = _first_accepted(acceptance)
        artifact = tmp_path / f"{base.connection_id}-fabrication.pdf"
        _write_minimal_pdf(artifact, _lines_of(base.verified_artifact) + [
            "SOURCE SHA-256", SOURCE_HASH])
        conn = dataclasses.replace(
            base,
            verified_artifact=str(artifact),
            sha256=hashlib.sha256(artifact.read_bytes()).hexdigest(),
            page_count=len(PdfReader(str(artifact)).pages),
            source_document_sha256=SOURCE_HASH,
            artifacts=(),
        )
        package = build_fabrication_package(
            _acceptance_with_one_connection(acceptance, conn),
            output_dir=tmp_path / "pkg")
        assert package.status == PACKAGE_STATUS_READY
        item = package.items[0]
        checks = {check.code: check for check in item.checks}
        assert checks[CHECK_SOURCE_DOCUMENT_IDENTITY_MATCHES_RECORDED].status == "PASSED"
        assert dict(item.observed)["source_document_sha256"] == SOURCE_HASH

    def test_both_hashes_are_recorded_and_remain_distinct(self, tmp_path):
        _, acceptance = _genuine_acceptance(tmp_path / "job")
        base = _first_accepted(acceptance)
        artifact = tmp_path / f"{base.connection_id}-fabrication.pdf"
        _write_minimal_pdf(artifact, _lines_of(base.verified_artifact) + [
            "SOURCE SHA-256", SOURCE_HASH])
        artifact_sha = hashlib.sha256(artifact.read_bytes()).hexdigest()
        conn = dataclasses.replace(
            base, verified_artifact=str(artifact), sha256=artifact_sha,
            page_count=1, source_document_sha256=SOURCE_HASH, artifacts=())
        package = build_fabrication_package(
            _acceptance_with_one_connection(acceptance, conn),
            output_dir=tmp_path / "pkg")
        item = package.items[0]
        manifest = json.loads(Path(package.manifest_path).read_text())
        manifest_item = manifest["drawings"][0]
        assert manifest_item["artifact_sha256"] == artifact_sha
        assert manifest_item["observed"]["source_document_sha256"] == SOURCE_HASH
        assert manifest_item["artifact_sha256"] != (
            manifest_item["observed"]["source_document_sha256"])
        assert item.artifact_sha256 != dict(item.observed)["source_document_sha256"]

    def test_a_reviewed_workflow_with_a_recorded_source_hash_is_ready_and_bound(
            self, tmp_path):
        """END TO END: the reviewed workflow's collection carries the server source
        hash; the generator prints it on the connection AND part sheets; 7AQ compares
        both to the acceptance and releases a READY package."""
        from tests.test_drawing_dispatch_single_part import _journey

        workflow = _journey(tmp_path)
        acceptance = accept_production_job(workflow)
        assert acceptance.status == "ACCEPTED"
        package = build_fabrication_package(
            acceptance, output_dir=tmp_path / "pkg")
        assert package.status == PACKAGE_STATUS_READY
        assert package.items
        for item in package.items:
            checks = {check.code: check for check in item.checks}
            assert checks[
                CHECK_SOURCE_DOCUMENT_IDENTITY_MATCHES_RECORDED].status == "PASSED"

    def test_a_changed_artifact_is_still_detected(self, tmp_path):
        _, acceptance = _genuine_acceptance(tmp_path / "job")
        conn = _first_accepted(acceptance)
        artifact = tmp_path / "changed.pdf"
        artifact.write_bytes(Path(conn.verified_artifact).read_bytes() + b"\n% tampered")
        changed = dataclasses.replace(conn, verified_artifact=str(artifact))
        package = build_fabrication_package(
            _acceptance_with_one_connection(acceptance, changed),
            output_dir=tmp_path / "pkg")
        assert package.status == PACKAGE_STATUS_BLOCKED
        codes = {
            issue.code for issue in package.issues if issue.severity == ISSUE_BLOCKER
        }
        assert CHECK_SOURCE_SHA256_MATCHES_RECORDED in codes


class TestDiagnosticPilotIsNotReviewedFabrication:
    def test_the_pilot_is_explicitly_not_a_production_package(self, tmp_path):
        from tests.test_real_world_a006_pilot_review_package import (
            _build as build_a006_pilot,
        )

        package = build_a006_pilot(tmp_path)
        manifest = json.loads(package.manifest_path.read_text())
        assert manifest["source_identity"]["status"] == "NOT_VERIFIED"
        assert manifest["source_identity"]["production_package"] is False
        assert manifest["status"] != "READY"
        assert "source_document_sha256" not in manifest

    def test_the_missing_catalogue_row_is_not_synthesised(self):
        from app.engineering_data.section_catalogue import CatalogueMatcher

        # 230X75PFC's flange/web thickness and unit weight are not in the source; no
        # catalogue row is invented to make A006 complete.
        assert CatalogueMatcher().match("230X75PFC") is None

    def test_the_welded_review_contract_states_the_required_definition(self):
        from app.cad_engine.exception_resolution import (
            WELDED_JOINT_REQUIRED_FIELDS,
        )

        assert set(WELDED_JOINT_REQUIRED_FIELDS) == {
            "connection_type", "joint_type", "base_plate", "web_plate",
            "base_mating_surface", "web_mating_surface", "weld_side", "weld_type",
            "weld_size_mm", "size_basis", "fillet_angle_deg",
            "run_start_x_mm", "run_end_x_mm", "provenance",
        }

    def test_unresolved_catalogue_and_connection_evidence_cannot_be_ready(
            self, tmp_path):
        from tests.test_real_world_production_shop_drawing_package import (
            _build as build_production_a006,
        )

        package = build_production_a006(tmp_path)
        codes = {item.code for item in package.blocked_items}
        assert CATALOGUE_SECTION_MISSING in codes
        assert CONNECTION_DRAWINGS_NOT_INCLUDED in codes
        assert package.status != "READY"
        assert package.manifest.get("fabrication_ready", False) is False
