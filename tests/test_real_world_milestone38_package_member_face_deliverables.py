"""MILESTONE 38 — PACKAGE-LEVEL REVIEWED MEMBER-FACE DELIVERABLES.

The reviewed member-hole answer and every tamper fixture here are SYNTHETIC. These
tests prove that a reviewed member-face group must reach the fabrication package as
BOTH the connection drawing's MEMBER FACE view and its own single-part sheet, that the
two artifacts must agree, and that they must carry the reviewed evidence. They do NOT
decide the real Selby CL004 face/datum/attachment questions.
"""
from __future__ import annotations

import dataclasses
import hashlib
import os
from pathlib import Path

os.environ.setdefault(
    "SUPABASE_URL", "https://ea-package-member-face.test.supabase.co")
os.environ.setdefault(
    "SUPABASE_SERVICE_ROLE_KEY", "ea-package-member-face-placeholder-not-a-credential")

import pytest  # noqa: E402
from pypdf import PdfReader  # noqa: E402

import app.cad_engine.project_workflow as workflow_module  # noqa: E402
from app.accuracy.selby_sheet_005 import (  # noqa: E402
    GENERAL_NOTES,
    GENERAL_NOTES_SOURCE,
    SOURCE_CONNECTION_PLATE_LABELS,
    SOURCE_DOCUMENT_SHA256,
    SOURCE_ISSUE_DATE,
    SOURCE_MATERIAL_LIST,
)
from app.accuracy.selby_sheet_005_inventory import (  # noqa: E402
    SELBY_SHEET_005_REV_A_ISSUE,
)
from app.cad_engine.fabrication_package import (  # noqa: E402
    CHECK_FAILED,
    CHECK_PASSED,
    CHECK_REVIEWED_MEMBER_FACE_DELIVERABLE,
    PACKAGE_STATUS_BLOCKED,
    PACKAGE_STATUS_READY,
    _project_checks,
    build_fabrication_package,
)
from app.cad_engine.member_face_holes import cut_member_face_holes  # noqa: E402
from app.cad_engine.production_acceptance import accept_production_job  # noqa: E402
from app.drawing_generator.interface import (  # noqa: E402
    generate_component_plate_detail_pdf,
    generate_multi_member_connection_fabrication_drawing_pdf,
)
from tests.test_real_world_ea_member_face_holes import (  # noqa: E402
    _group,
    _validated_cl004,
)
from tests.test_real_world_ea_member_hole_workflow import (  # noqa: E402
    _prepare,
    _resolutions,
)
from tests.test_real_world_multi_member_connection import (  # noqa: E402
    JOURNEY_PROJECT_ID,
    JOURNEY_SOURCE_DRAWING_ID,
)

UNRESOLVED_NOTE = "UNRESOLVED: CL004-to-PL008 attachment offset remains unestablished."


def _notes():
    return (
        *GENERAL_NOTES,
        "SOURCE PLATE LABELS (SELBY-C1136 p5): "
        + "; ".join(SOURCE_CONNECTION_PLATE_LABELS["VIEW A-A"]),
    )


def _acceptance(prepared, root: Path, *, single_part_marks=("PL008", "CL004")):
    workflow = workflow_module.resolve_project_connection(
        workflow=prepared.workflow,
        package_id=prepared.exception.connection_tasks[0].review_package_id,
        resolutions=_resolutions(prepared.exception.connection_tasks[0]),
        output_dir=root / "drawings",
        general_notes=_notes(),
        general_notes_source=GENERAL_NOTES_SOURCE,
        drawing_date=SOURCE_ISSUE_DATE,
        single_part_member_marks=single_part_marks,
        source_issue=SELBY_SHEET_005_REV_A_ISSUE,
        source_material_list=SOURCE_MATERIAL_LIST,
    )
    return workflow, accept_production_job(workflow)


def _replace_artifact(acceptance, *, suffix: str, replacement: Path):
    """Replace one accepted artifact with a VALID file whose recorded hash is updated.

    This is the package layer's real threat shape: every individual file exists, opens,
    hashes to its recorded value and carries a title block; only the EVIDENCE disagrees.
    """
    conn = acceptance.connections[0]
    new_hash = hashlib.sha256(replacement.read_bytes()).hexdigest()
    artifacts = tuple(
        dataclasses.replace(
            artifact, path=str(replacement), sha256=new_hash,
            page_count=1, artifact_exists=True)
        if artifact.path.endswith(suffix) else artifact
        for artifact in conn.artifacts
    )
    connection = dataclasses.replace(conn, artifacts=artifacts)
    return dataclasses.replace(
        acceptance, connections=(connection,) + tuple(acceptance.connections[1:]))


def _tampered_part(root: Path, *, centres) -> Path:
    """A valid angle-face part sheet with the SAME mark and a DIFFERENT reviewed centre."""
    group = _group(centres=centres, unresolved_notes=(UNRESOLVED_NOTE,))
    result = cut_member_face_holes(_validated_cl004(), 1, group)
    path = root / "CONN-SELBY-VIEW-AA-CL004-tampered.pdf"
    generate_component_plate_detail_pdf(
        result.face_plate_solid, path,
        mark="CL004", section="90X10EA", length_mm=165, quantity=1,
        revision="A", date=SOURCE_ISSUE_DATE, drawing_number="FAB-CL004",
        detail_title="ANGLE LEG FACE — COMPONENT DETAIL", dimension_label="FACE",
        extra_info_lines=(
            f"REVIEWED FACE: {result.face} (DATUM {result.datum_end})",
            "CENTRES: " + " | ".join(
                f"({hole.face_x_mm:g}, {hole.face_y_mm:g})"
                for hole in result.measured_holes),
            UNRESOLVED_NOTE,
            "REVIEW PROVENANCE: HUMAN_SUPPLEMENTED",
            "ASSEMBLY/DETAIL CONSISTENCY: VERIFIED",
        ),
        general_notes=("REVIEWED MEMBER-FACE HOLES — see source line.",),
        general_notes_source="SYNTHETIC TAMPER FIXTURE",
    )
    return path


def _stripped_connection(root: Path, workflow) -> Path:
    """A VALID connection sheet for the same connection WITHOUT the MEMBER FACE view."""
    assembly = workflow.connection_records[0].pipeline.reviewed_assembly
    cl004 = next(m for m in assembly.members if m.mark == "CL004")
    stripped_geometry = dataclasses.replace(
        cl004.geometry, member_hole_group=None, member_face_result=None)
    stripped = dataclasses.replace(
        assembly,
        members=tuple(
            dataclasses.replace(member, geometry=stripped_geometry)
            if member.mark == "CL004" else member
            for member in assembly.members),
    )
    connection_id = workflow.connection_records[0].dispatch_result.connection_id
    path = root / "stripped" / f"{connection_id}-fabrication.pdf"
    path.parent.mkdir(parents=True, exist_ok=True)
    generate_multi_member_connection_fabrication_drawing_pdf(
        stripped, path, date=SOURCE_ISSUE_DATE,
        project_id=JOURNEY_PROJECT_ID,
        source_drawing_id=JOURNEY_SOURCE_DRAWING_ID,
        source_document_sha256=SOURCE_DOCUMENT_SHA256,
        source_material_list=SOURCE_MATERIAL_LIST,
        general_notes=_notes(), general_notes_source=GENERAL_NOTES_SOURCE,
    )
    assert "MEMBER FACE — CL004" not in " ".join(
        line for page in PdfReader(str(path)).pages
        for line in (page.extract_text() or "").splitlines())
    return path


def _replace_primary(acceptance, workflow, replacement: Path):
    """Replace the PRIMARY connection artifact and every recorded path/hash mirror."""
    conn = acceptance.connections[0]
    new_hash = hashlib.sha256(replacement.read_bytes()).hexdigest()
    artifacts = (
        dataclasses.replace(
            conn.artifacts[0], path=str(replacement), sha256=new_hash,
            page_count=1, artifact_exists=True),
        *conn.artifacts[1:],
    )
    connection = dataclasses.replace(
        conn, verified_artifact=str(replacement), sha256=new_hash,
        page_count=1, artifact_exists=True, artifacts=artifacts)
    summary = dataclasses.replace(
        acceptance.summary,
        verified_artifacts=tuple(
            str(replacement) if path == conn.verified_artifact else path
            for path in acceptance.summary.verified_artifacts),
    )
    return dataclasses.replace(
        acceptance,
        connections=(connection,) + tuple(acceptance.connections[1:]),
        summary=summary,
        verified_artifacts=tuple(
            str(replacement) if path == conn.verified_artifact else path
            for path in acceptance.verified_artifacts),
    )


@pytest.fixture(scope="module")
def prepared():
    return _prepare()


# ======================================================================================
# 1. The genuine package requires and cross-checks the reviewed deliverables.
# ======================================================================================
def test_the_genuine_package_requires_and_cross_checks_the_reviewed_deliverables(
        prepared, tmp_path):
    workflow, acceptance = _acceptance(prepared, tmp_path)
    assert acceptance.status == "ACCEPTED"
    package = build_fabrication_package(acceptance, output_dir=tmp_path / "package")
    assert package.status == PACKAGE_STATUS_READY
    checks = _project_checks(acceptance, package.items)
    check = next(c for c in checks
                 if c.code == CHECK_REVIEWED_MEMBER_FACE_DELIVERABLE)
    assert check.status == CHECK_PASSED
    assert "RP-0001/CL004" in check.detail


# ======================================================================================
# 2. Negative control: the ORIGINAL defect — a valid part sheet with a different centre.
# ======================================================================================
def test_a_contradictory_part_centre_blocks_the_package(prepared, tmp_path):
    workflow, acceptance = _acceptance(prepared, tmp_path)
    tampered = _tampered_part(
        tmp_path, centres=((30.0, 45.0), (130.0, 45.0)))
    acceptance = _replace_artifact(
        acceptance, suffix="CL004-part.pdf", replacement=tampered)
    package = build_fabrication_package(acceptance, output_dir=tmp_path / "package")
    assert package.status == PACKAGE_STATUS_BLOCKED
    issue = next(i for i in package.issues
                 if i.code == CHECK_REVIEWED_MEMBER_FACE_DELIVERABLE)
    assert "CENTRES differs" in issue.detail
    assert "(45, 130)" in issue.detail
    assert "(45, 120)" in issue.detail
    assert "not the reviewed" in issue.detail


def test_a_missing_reviewed_member_face_part_sheet_blocks_the_package(
        prepared, tmp_path):
    workflow, acceptance = _acceptance(prepared, tmp_path)
    conn = acceptance.connections[0]
    connection = dataclasses.replace(
        conn,
        artifacts=tuple(
            artifact for artifact in conn.artifacts
            if not artifact.path.endswith("CL004-part.pdf")),
    )
    acceptance = dataclasses.replace(
        acceptance, connections=(connection,) + tuple(acceptance.connections[1:]))
    package = build_fabrication_package(acceptance, output_dir=tmp_path / "package")
    assert package.status == PACKAGE_STATUS_BLOCKED
    issue = next(i for i in package.issues
                 if i.code == CHECK_REVIEWED_MEMBER_FACE_DELIVERABLE)
    assert "no packaged single-part sheet" in issue.detail


def test_a_connection_drawing_without_the_member_face_view_blocks_the_package(
        prepared, tmp_path):
    workflow, acceptance = _acceptance(prepared, tmp_path)
    stripped = _stripped_connection(tmp_path, workflow)
    acceptance = _replace_primary(acceptance, workflow, stripped)
    package = build_fabrication_package(acceptance, output_dir=tmp_path / "package")
    assert package.status == PACKAGE_STATUS_BLOCKED
    issue = next(i for i in package.issues
                 if i.code == CHECK_REVIEWED_MEMBER_FACE_DELIVERABLE)
    assert "missing from the connection drawing" in issue.detail
    assert "CENTRES" in issue.detail


# ======================================================================================
# 3. Packages with no reviewed member-hole group are unchanged.
# ======================================================================================
def test_no_reviewed_group_adds_no_blocker_or_false_claim(tmp_path):
    prepared = _prepare(request_marks=())
    workflow, acceptance = _acceptance(
        prepared, tmp_path, single_part_marks=("PL008",))
    assert acceptance.status == "ACCEPTED"
    package = build_fabrication_package(acceptance, output_dir=tmp_path / "package")
    assert package.status == PACKAGE_STATUS_READY
    checks = _project_checks(acceptance, package.items)
    check = next(c for c in checks
                 if c.code == CHECK_REVIEWED_MEMBER_FACE_DELIVERABLE)
    assert check.status == CHECK_PASSED
    assert "no applied reviewed member-face decision" in check.detail
    assert not any(i.code == CHECK_REVIEWED_MEMBER_FACE_DELIVERABLE
                   for i in package.issues)
