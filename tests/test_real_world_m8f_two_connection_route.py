"""M8F — A PRIOR PLACEMENT ARTIFACT REACHES A LATER TWO-CONNECTION PACKAGE.

WHAT THIS PROVES
================
This is the full route-level multi-connection proof the M8F brief requires. It uses the
genuine Selby page-5 two-connection workflow (VIEW A-A and VIEW B-B):

  * revision 0 requests a placement review for VIEW A-A only (B never requires one);
  * request 1 addresses A, records a SYNTHETIC reviewed placement set, generates and
    independently verifies A's assembly sheet, and persists its durable identity in A's
    revision-1 stage evidence;
  * request 1's local workspace is deleted;
  * request 2 addresses B with scope (A, B);
  * the package must recover A's recorded sheet from durable storage, attribute it to A,
    deliver it, and NOT require a placement artifact for B (which never requested one).

The placement transforms are explicitly synthetic contract values layered over the
existing Selby fixture; they are not a reviewed Selby/A007 decision. No database, Storage,
migration or Git mutation occurs.
"""
from __future__ import annotations

import dataclasses
import hashlib
import os
import shutil

os.environ.setdefault("SUPABASE_URL", "https://m8f-two-connection.test.supabase.co")
os.environ.setdefault(
    "SUPABASE_SERVICE_ROLE_KEY", "m8f-two-connection-placeholder")

import pytest  # noqa: E402

import app.production_review_resolution as resolution  # noqa: E402
import app.production_coordinate_frames as frames_module  # noqa: E402
from app.cad_engine.exception_resolution import (  # noqa: E402
    TASK_PROVIDE_LOCATION,
    TASK_PROVIDE_PLATE,
)
from app.cad_engine.project_coordinate_frames import (  # noqa: E402
    HANDEDNESS_RIGHT_HANDED,
    ROTATION_UNITS_DEGREES,
    UNITS_MM,
)
from app.production_review_resolution import ReviewedComponentPlacements  # noqa: E402
from tests import test_real_world_selby_sheet_005_complete as selby  # noqa: E402
from tests.m8g_synthetic_schedule import (  # noqa: E402
    schedule_provider,
    synthetic_schedule,
)
from tests.test_real_world_production_package_composition import (  # noqa: E402
    _ArtifactClient,
    _Storage,
)
from tests.test_real_world_selby_sheet_005_two_request_production_route import (  # noqa: E402
    FRAME_ID,
    INSTANCE,
    OWNER,
    PROJECT,
    _Store,
    _Pointer,
    _binding,
    _install,
    _request,
)

ASSY_A = "SYNTHETIC-SELBY-AA"
CITATION = "SYNTHETIC M8F TEST PLACEMENT — not a reviewed Selby decision"


def _rev0_with_a_placement_request():
    """The genuine page-5 two-connection workflow, with A's placement task requested."""
    page5 = selby._page5_capture()
    marks = tuple(member["mark"] for member in page5["raw_members"])
    aa = next(c for c in page5["raw_connections"]
              if c["detail_reference"] == "VIEW A-A")
    bb = next(c for c in page5["raw_connections"]
              if c["detail_reference"] == "VIEW B-B")
    entries = [
        {**entry, "page_num": selby.SOURCE_PAGE_NUMBER,
         "source_drawing_number": page5.get("drawing_number"),
         "source_revision": page5.get("revision")}
        for entry in (aa, bb)
    ]
    full = selby.intake_page_extractions(
        [page5], project_id=selby.JOURNEY_PROJECT_ID,
        source_drawing_id=selby.JOURNEY_SOURCE_DRAWING_ID,
        known_member_marks=marks, drawing_set_page_count=selby.SELBY_PAGE_COUNT)
    scoped = selby.create_project_connection_collection(
        entries, project_id=selby.JOURNEY_PROJECT_ID,
        source_drawing_id=selby.JOURNEY_SOURCE_DRAWING_ID,
        known_member_marks=marks)
    intake = dataclasses.replace(full, collection=scoped)
    initial = selby.evaluate_project_for_automation(scoped, intake=intake)
    built = selby.build_exception_resolution_package(
        initial, scoped, member_rows=selby._MEMBER_ROWS)
    groups = {group.review_package_id: group for group in built.connection_tasks}
    addressed = {}
    for package_id in groups:
        candidate = next(
            candidate for candidate in scoped.candidates
            if candidate.review_package_id == package_id)
        addressed[candidate.package.extraction.detail_reference] = package_id
    workflow = selby.workflow_module.start_project_workflow(
        scoped, intake=intake, member_rows=selby._MEMBER_ROWS,
        member_placements=selby._MEMBER_PLACEMENTS,
        section_matcher=selby._Matcher(), plate_joint_reader=selby._plate_joint,
        request_component_placement_package_ids=(addressed["VIEW A-A"],),
        component_placement_assembly_reference=ASSY_A,
    )
    collection = dataclasses.replace(
        scoped, project_id=PROJECT,
        source_document_sha256=selby.SOURCE_DOCUMENT_SHA256)
    workflow = dataclasses.replace(
        workflow, project_id=PROJECT, _collection=collection)
    return workflow, groups, addressed


def _frame_row() -> dict:
    return {
        "project_id": PROJECT, "frame_revision": 1,
        "name": "M8F SYNTHETIC SELBY FRAME",
        "origin_description": "SYNTHETIC origin at the 005 member start",
        "x_axis_description": "SYNTHETIC project X",
        "y_axis_description": "SYNTHETIC project Y",
        "z_axis_description": "SYNTHETIC project Z (member length)",
        "units": UNITS_MM, "rotation_units": ROTATION_UNITS_DEGREES,
        "handedness": HANDEDNESS_RIGHT_HANDED,
        "rationale": "SYNTHETIC M8F test frame; not a reviewed engineering frame",
        "declared_by": OWNER, "current": True, "id": FRAME_ID,
    }


def _answer_for_a(workflow, package_id, group):
    candidate = next(
        candidate for candidate in workflow.collection.candidates
        if candidate.review_package_id == package_id)
    members = list(candidate.package.extraction.connected_member_references)
    resolutions = selby._aa_resolutions(group)
    plate_answer = next(
        resolution.answer for resolution in resolutions
        if resolution.task_type == TASK_PROVIDE_PLATE)
    location = next(
        resolution.answer for resolution in resolutions
        if resolution.task_type == TASK_PROVIDE_LOCATION)
    plate_mark = plate_answer["plate_mark"]
    components = []

    def entry(kind, mark, transform):
        return {
            "component_id": f"{kind}:{mark}", "component_kind": kind,
            "component_mark": mark, "occurrence": 1,
            "decision_state": "SUPPLIED",
            "rationale": "SYNTHETIC M8F reviewer placement decision",
            "frame_id": FRAME_ID,
            "x_mm": float(transform[0]), "y_mm": float(transform[1]),
            "z_mm": float(transform[2]),
            "rotation_x_deg": float(transform[3]),
            "rotation_y_deg": float(transform[4]),
            "rotation_z_deg": float(transform[5]),
            "geometry_provenance": "HUMAN_REVIEWED",
            "source_citation": CITATION,
        }

    for mark in members:
        placement = selby._MEMBER_PLACEMENTS[mark]
        components.append(entry("MEMBER", mark, (
            placement.x, placement.y, placement.z,
            placement.rotation_x, placement.rotation_y, placement.rotation_z)))
    components.append(entry("PLATE", plate_mark, (
        location["x"], location["y"], location["z"],
        location["rotation_x"], location["rotation_y"], location["rotation_z"])))
    return {"assembly_id": ASSY_A, "components": components}


def test_a_prior_connection_placement_reaches_a_later_scoped_package(
        monkeypatch, tmp_path):
    workflow0, groups, addressed = _rev0_with_a_placement_request()
    a_id, b_id = addressed["VIEW A-A"], addressed["VIEW B-B"]
    store = _Store()
    store.seed(workflow0)
    pointer = _Pointer()
    storage = _Storage()
    artifacts = _ArtifactClient(storage)
    _install(monkeypatch, store, pointer, artifacts)
    _install.workflow0 = workflow0
    # M8G — explicit test membership for the synthetic assembly A. The genuine page-5 rows
    # do not state an assembly; production would refuse this without a human decision.
    monkeypatch.setattr(
        resolution, "assembly_schedule_for_project",
        schedule_provider({ASSY_A: synthetic_schedule(
            ASSY_A, ("005", "PL008", "CL004"))}))
    monkeypatch.setattr(
        frames_module, "current_frame_rows_for_project",
        lambda project_id, *, client=None: (_frame_row(),))
    (tmp_path / "request-1").mkdir()
    (tmp_path / "request-2").mkdir()

    first_request = _request(
        expected_revision=0,
        resolutions=selby._aa_resolutions(groups[a_id]),
        single_parts=("PL008", "CL004"),
        scope=(a_id,))
    first_request = dataclasses.replace(
        first_request,
        reviewed_component_placements=ReviewedComponentPlacements(
            assembly_id=ASSY_A,
            answer=_answer_for_a(workflow0, a_id, groups[a_id]),
            evidence="SYNTHETIC M8F reviewer evidence"))
    first = resolution.resolve_production_connection(
        binding=_binding(), package_id=a_id, request=first_request,
        artifact_client=artifacts, review_client=store, claim_client=None,
        pointer_client=None, section_matcher=selby._Matcher(),
        repository=store, history=None, working_dir=tmp_path / "request-1")
    assert first.review_revision == 1
    assert first.placement is not None and first.placement["complete"] is True

    snapshot = store.load_review_snapshot(PROJECT, 1, review_instance_id=INSTANCE)
    a_item = next(item for item in snapshot.items
                  if item.review_package_id == a_id)
    entry = a_item.evidence["production_stages"]["placement_artifact"]
    stored = storage.objects[entry["durable_path"]]
    assert hashlib.sha256(stored).hexdigest() == entry["sha256"]
    # B never requested placement review.
    b_item = next(item for item in snapshot.items
                  if item.review_package_id == b_id)
    assert "placement_artifact" not in b_item.evidence.get(
        "production_stages", {})

    shutil.rmtree(tmp_path / "request-1")  # A's local sheet is gone

    second_request = _request(
        expected_revision=1,
        resolutions=selby._journey_reviewer_resolutions(groups[b_id]),
        single_parts=("005", "PL018", "PL032", "PL025"),
        scope=(a_id, b_id))
    second = resolution.resolve_production_connection(
        binding=_binding(), package_id=b_id, request=second_request,
        artifact_client=artifacts, review_client=store, claim_client=None,
        pointer_client=None, section_matcher=selby._Matcher(),
        repository=store, history=None, working_dir=tmp_path / "request-2")

    package = second.to_response()["package"]
    assert package["status"] == "READY", (package, second.placement)
    assert package["delivery_status"] == "COMPLETE"
    block = package["manifest"]["reviewed_placement"]
    placements = {item["review_package_id"]: item for item in block["placements"]}
    assert a_id in placements
    assert b_id not in placements  # no placement review was requested for B
    assert placements[a_id]["artifact"]["artifact_sha256"] == entry["sha256"]
    delivered = next(
        artifact for artifact in package["artifacts"]
        if artifact["drawing_number"] == entry["drawing_number"])
    assert delivered["uploaded"] is True
    assert storage.objects[delivered["durable_path"]] == stored
    # A's connection artifact and the other non-placement artifacts are still present.
    assert any("STEELSPEC-" in artifact["drawing_number"]
               for artifact in package["artifacts"])
