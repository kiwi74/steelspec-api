"""7AR MULTI-ARTIFACT PACKAGING — every accepted, verified artifact becomes an item.

WHAT THIS PROVES
================
- A genuine accepted connection plus one verified single-part artifact produces TWO
  package items: the unchanged primary connection sheet (STEELSPEC-00N) and a part sheet
  with a deterministic ordinal suffix on the same number (STEELSPEC-00N-2).
- The part item carries its 7AG artifact kind and the piece mark OBSERVED from its own
  title block; the primary item's established fields and manifest shape are unchanged.
- Missing or changed secondary artifacts block the package and write nothing.
- FAILED / NOT_VERIFIABLE artifacts cannot enter an accepted package: 7AQ marks the job
  NOT_ACCEPTED and 7AR produces BLOCKED with no items.
- Naming, ordering and manifests are deterministic.
"""
from __future__ import annotations

import json
import os

os.environ.setdefault("SUPABASE_URL", "https://7ar-multi.test.supabase.co")
os.environ.setdefault("SUPABASE_SERVICE_ROLE_KEY", "7ar-multi-placeholder-not-a-credential")

import pytest  # noqa: E402

from app.cad_engine.drawing_output_verification import (  # noqa: E402
    VERIFICATION_STATUS_FAILED,
    VERIFICATION_STATUS_NOT_VERIFIABLE,
    VERIFICATION_STATUS_VERIFIED,
)
from app.cad_engine.fabrication_package import (  # noqa: E402
    CHECK_SOURCE_ARTIFACT_PRESENT,
    CHECK_SOURCE_SHA256_MATCHES_RECORDED,
    PACKAGE_STATUS_BLOCKED,
    PACKAGE_STATUS_READY,
    build_fabrication_package,
)
from app.cad_engine.production_acceptance import (  # noqa: E402
    ACCEPTANCE_STATUS_ACCEPTED,
    ACCEPTANCE_STATUS_NOT_ACCEPTED,
    accept_production_job,
)
from tests.test_production_acceptance_multi_artifact import (  # noqa: E402
    _workflow_with_secondary,
)
from tests.test_project_extraction_intake import needs_real_capture  # noqa: E402
from tests.test_project_workflow import (  # noqa: E402
    CANDIDATE_IDS,
    _full_sequence,
)


def _accepted_with_part(tmp_path, status=VERIFICATION_STATUS_VERIFIED):
    w3 = _full_sequence(tmp_path / "journey")[-1]
    workflow, part, primary_path = _workflow_with_secondary(
        w3, CANDIDATE_IDS[0], tmp_path=tmp_path, secondary_status=status)
    acceptance = accept_production_job(workflow)
    return acceptance, part, primary_path


# ======================================================================================
# 1. Two distinct items, deterministic numbering/order, correct metadata.
# ======================================================================================
@needs_real_capture
def test_a_verified_part_sheet_becomes_a_second_package_item(tmp_path):
    acceptance, part, primary_path = _accepted_with_part(tmp_path)
    assert acceptance.status == ACCEPTANCE_STATUS_ACCEPTED

    output = tmp_path / "pkg"
    package = build_fabrication_package(acceptance, output_dir=output)

    assert package.status == PACKAGE_STATUS_READY
    assert len(package.items) == 4  # three connections + one part sheet
    assert [item.drawing_number for item in package.items] == [
        "STEELSPEC-001", "STEELSPEC-001-2", "STEELSPEC-002", "STEELSPEC-003"]
    assert [item.filename for item in package.items] == [
        "STEELSPEC-001.pdf", "STEELSPEC-001-2.pdf",
        "STEELSPEC-002.pdf", "STEELSPEC-003.pdf"]

    primary, part_item = package.items[0], package.items[1]
    # Primary connection item is unchanged, including its artifact identity.
    assert primary.artifact_kind is None and primary.piece_mark is None
    assert primary.source_artifact == primary_path
    assert primary.drawing_number == "STEELSPEC-001"

    # Part item carries its own kind, piece mark and bytes.
    assert part_item.artifact_kind == "SINGLE_PART"
    assert part_item.piece_mark == "005"
    assert part_item.source_artifact == str(part)
    assert part_item.artifact_sha256 == part_item.recorded_sha256
    assert part_item.packaged_path == "drawings/STEELSPEC-001-2.pdf"
    assert (output / part_item.packaged_path).read_bytes() == part.read_bytes()

    assert package.summary.total_accepted_connections == 3
    assert package.summary.total_drawing_artifacts == 4
    assert package.summary.verified_artifacts == 4
    assert package.issues == ()


@needs_real_capture
def test_manifest_preserves_kind_piece_mark_and_source(tmp_path):
    acceptance, part, _ = _accepted_with_part(tmp_path)
    package = build_fabrication_package(acceptance, output_dir=tmp_path / "pkg")
    manifest = json.loads((tmp_path / "pkg" / "project-manifest.json").read_text())
    drawings = manifest["drawings"]
    assert [d["drawing_number"] for d in drawings] == [
        "STEELSPEC-001", "STEELSPEC-001-2", "STEELSPEC-002", "STEELSPEC-003"]

    primary = drawings[0]
    assert "artifact_kind" not in primary and "piece_mark" not in primary
    assert primary["source_artifact"] == str(package.items[0].source_artifact)

    part = drawings[1]
    assert part["artifact_kind"] == "SINGLE_PART"
    assert part["piece_mark"] == "005"
    assert part["source_artifact"] == package.items[1].source_artifact
    assert part["artifact_sha256"] == package.items[1].artifact_sha256
    assert part["observed"]["mark"] == "005"
    assert part["observed"]["quantity"] == "3"


# ======================================================================================
# 2. Missing or changed secondary artifacts block and write nothing.
# ======================================================================================
@needs_real_capture
def test_a_missing_part_sheet_blocks_and_writes_nothing(tmp_path):
    acceptance, part, _ = _accepted_with_part(tmp_path)
    part.unlink()

    package = build_fabrication_package(acceptance, output_dir=tmp_path / "pkg")

    assert package.status == PACKAGE_STATUS_BLOCKED
    assert package.manifest_path is None
    assert not (tmp_path / "pkg" / "drawings").exists()
    failed = [check for item in package.items for check in item.checks
              if check.code == CHECK_SOURCE_ARTIFACT_PRESENT and check.status == "FAILED"]
    assert failed, package.issues


@needs_real_capture
def test_a_changed_part_sheet_blocks_and_writes_nothing(tmp_path):
    acceptance, part, _ = _accepted_with_part(tmp_path)
    part.write_bytes(b"changed after verification")

    package = build_fabrication_package(acceptance, output_dir=tmp_path / "pkg")

    assert package.status == PACKAGE_STATUS_BLOCKED
    assert package.manifest_path is None
    assert not (tmp_path / "pkg" / "drawings").exists()
    failed = [check for item in package.items for check in item.checks
              if check.code == CHECK_SOURCE_SHA256_MATCHES_RECORDED
              and check.status == "FAILED"]
    assert failed, package.issues


# ======================================================================================
# 3. FAILED / NOT_VERIFIABLE artifacts cannot enter an accepted package.
# ======================================================================================
@pytest.mark.parametrize("status", [
    VERIFICATION_STATUS_FAILED, VERIFICATION_STATUS_NOT_VERIFIABLE,
], ids=["failed", "not-verifiable"])
@needs_real_capture
def test_unverified_artifacts_cannot_enter_the_package(tmp_path, status):
    acceptance, _, _ = _accepted_with_part(tmp_path, status=status)

    assert acceptance.status == ACCEPTANCE_STATUS_NOT_ACCEPTED
    package = build_fabrication_package(acceptance, output_dir=tmp_path / "pkg")

    assert package.status == PACKAGE_STATUS_BLOCKED
    assert package.items == ()
    assert package.manifest_path is None


# ======================================================================================
# 4. Determinism.
# ======================================================================================
@needs_real_capture
def test_package_naming_and_manifest_are_deterministic(tmp_path):
    acceptance, _, _ = _accepted_with_part(tmp_path)
    first = build_fabrication_package(acceptance, output_dir=tmp_path / "pkg-a")
    second = build_fabrication_package(acceptance, output_dir=tmp_path / "pkg-b")

    assert [item.drawing_number for item in first.items] == \
        [item.drawing_number for item in second.items]
    assert [item.filename for item in first.items] == \
        [item.filename for item in second.items]
    assert [item.artifact_sha256 for item in first.items] == \
        [item.artifact_sha256 for item in second.items]
    assert dict(first.manifest) == dict(second.manifest)
