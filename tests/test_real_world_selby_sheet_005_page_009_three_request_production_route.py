"""Three connections across three sequential production requests — Selby page 5 + page 9.

WHAT THIS PROVES
================
Two captured connections on Selby C1136 sheet 005 page 5 (VIEW A-A, VIEW B-B) and one
captured connection on page 9 of the SAME drawing set (VIEW B-B: 009X + PL008) resolve
across three successive requests. Each request resumes the genuine persisted review chain
from the previous request; each earlier request's whole local workspace is deleted before
the next request runs.

The final package contains exactly the three requested connections and ten drawings. The
three A artifacts and five B artifacts are RECOVERED from durable Storage — their local
workspaces no longer exist — and each drawing is attributed to its own connection,
package and producing revision.

THE POINTER LIMITATION THIS FILE PINS
=====================================
`projects.fab_drawings_pdf_path` holds one last-write value. At request 3 it names B, so it
cannot attest A. The fix records a per-connection OBSERVATION in the prior connection's
carried production-stage JSON: at revision 2 the column still held A's recorded durable
path, and that observation is carried forward. The gate reads each connection's own
observation; inequality with the current column is UNKNOWN and fails closed.

Only external collaborators are doubled (claim, pointer, Storage, frame lookup, the review
store's rows). The route, resolver, 7AQ, 7AR, replay and package composition are real.
No database, Storage or network is touched.
"""
from __future__ import annotations

import copy
import dataclasses
import hashlib
import json
import os
import shutil
import types
from pathlib import Path

import pytest
from pypdf import PdfReader

os.environ.setdefault("SUPABASE_URL", "https://selby-three-request.test.supabase.co")
os.environ.setdefault("SUPABASE_SERVICE_ROLE_KEY", "test-service-role")
os.environ.setdefault("SUPABASE_ANON_KEY", "test-anon")

from app import production_review_resolution as resolution  # noqa: E402
from app.cad_engine.connection_review_snapshot import (  # noqa: E402
    POINTER_ATTESTATION_KEY,
    STAGE_EVIDENCE_KEY,
)
from app.cad_engine.exception_resolution import (  # noqa: E402
    HumanResolution,
    TASK_PROVIDE_CONNECTION_IDENTITY,
    TASK_PROVIDE_HOLE_DIAMETER,
    TASK_PROVIDE_PLATE,
    TASK_SELECT_ATTACHMENT,
    TASK_SELECT_MEMBER,
)
from app.cad_engine.placement import MemberPlacement  # noqa: E402
from app.cad_engine.drawing_output_verification import (  # noqa: E402
    _circle_paths_with_style,
)
from app.cad_engine.plate_hole_detail import (  # noqa: E402
    PlateHoleDetail,
    resolve_hole_placement,
)
from app.cad_engine.plate_joint_readiness import JointDecisionRead  # noqa: E402
from app.cad_engine.weld_requirements import WeldRequirement  # noqa: E402
from app.drawing_generator.pdf_builder import (  # noqa: E402
    CONNECTION_DETAIL_SINGLE_SCALE,
    CROSS_SECTION_ORIGIN_MM,
    _reviewed_hole_feature_lines,
)
from app.production_fabrication_artifact import (  # noqa: E402
    connection_artifact_segment,
    durable_object_path,
    durable_single_part_object_path,
)
from app.production_review.project_workflow_resumption import ResumptionRefused  # noqa: E402
from tests import test_real_world_selby_sheet_005_complete as selby  # noqa: E402
from tests import test_real_world_selby_sheet_005_two_request_production_route as two  # noqa: E402
from tests.test_real_world_production_package_composition import (  # noqa: E402
    _ArtifactClient,
    _Storage,
)

PROJECT = two.PROJECT
OWNER = two.OWNER
INSTANCE = two.INSTANCE
FRAME_ID = two.FRAME_ID

_AN_A = "CONN-SELBY-VIEW-AA"
_AN_B = "CONN-SELBY-VIEW-BB"
_AN_C = "CONN-SELBY-P009-VIEW-BB"

_PAGES_6_10 = Path(__file__).parent / "data" / "selby_square_pages_6_10_extractions.json"


def _page9_capture():
    data = json.loads(_PAGES_6_10.read_text())
    page9 = data[3]
    assert page9["page_number"] == 9
    return copy.deepcopy(page9)


class _JointStore:
    """The recorded plate-joint decisions, per plate mark.

    PL008 is used by A (carrier 005) and C (carrier 009X). The store's governing rule is
    "highest review revision governs". C's reviewed decision is appended after request 1,
    so it supersedes A's only for the request that re-evaluates PL008 — C. A is replayed,
    never re-evaluated.
    """

    def __init__(self) -> None:
        self.history: dict[str, list[dict]] = {
            mark: [self._decision(mark, "005", 0)]
            for mark in ("PL008", "PL018", "PL032", "PL025")
        }

    @staticmethod
    def _decision(plate_mark: str, carrier_mark: str, revision: int) -> dict:
        return {
            "project_id": selby.JOURNEY_PROJECT_ID,
            "plate_mark": plate_mark,
            "carrier_mark": carrier_mark,
            "decision_kind": "RESOLVED_HUMAN",
            "rationale": "HUMAN-SUPPLIED TEST DATA (Selby three-connection fixture)",
            "joint_face_statement": (
                "welded to the carrier's web, fillet all round (reviewer fixture)"),
            "datum_statement": "measured from the carrier's start end (reviewer fixture)",
            "datum_offset_mm": None,
            "evidence_document_id": None,
            "evidence_page": None,
            "review_revision": revision,
        }

    def read(self, plate_mark: str) -> JointDecisionRead:
        return JointDecisionRead(
            decisions=tuple(self.history.get(plate_mark, ())), store_read=True)

    def add(self, plate_mark: str, carrier_mark: str, revision: int) -> None:
        self.history.setdefault(plate_mark, []).append(
            self._decision(plate_mark, carrier_mark, revision))


_MEMBER_ROWS = dict(selby._MEMBER_ROWS)
_MEMBER_ROWS["009X"] = {
    "mark": "009X", "section_name": "310UB40", "section_name_raw": "310UB40",
    "section_family": "UB", "length_mm": 676, "grade": "300", "quantity": 1,
    "review_status": "approved", "source_page": 9,
    "source_drawing_id": selby.JOURNEY_SOURCE_DRAWING_ID,
}
_MEMBER_PLACEMENTS = dict(selby._MEMBER_PLACEMENTS)
_MEMBER_PLACEMENTS["009X"] = MemberPlacement(
    x=0.0, y=0.0, z=0.0, rotation_x=0.0, rotation_y=0.0, rotation_z=0.0)

_C_EVIDENCE = (
    "SELBY-C1136 sheet 009x rev A, page 9, VIEW B-B: member 009X with plate "
    "PL008-180X20FLX340LG; '4 X 22' holes, chain 85|170|85 along the 340 mm plate and "
    "45|90|45 across its 180 mm width (reviewer fixture).")

_C_ANSWERS = {
    **selby._AA_ANSWERS,
    TASK_SELECT_MEMBER: ("009X", "PL008"),
    TASK_SELECT_ATTACHMENT: [
        {"member_mark": "009X", "surface_reference": "START"},
        {"member_mark": "PL008", "surface_reference": "START"},
    ],
    # The page-9 located feature is the SAME reviewed geometry as page 5, but it is bound to
    # THIS page's address. The inherited page-5 answer's binding is replaced deliberately: a
    # page-5 binding on the page-9 connection is exactly what the binding guard refuses.
    TASK_PROVIDE_HOLE_DIAMETER: {
        "quantity": 4, "diameter_mm": 22.0,
        "centres": [[85.0, 45.0], [255.0, 45.0], [85.0, 135.0], [255.0, 135.0]],
        "source_binding": {
            "source_callout": "4 X 22",
            "document_sha256": selby.SOURCE_DOCUMENT_SHA256,
            "drawing_id": selby.JOURNEY_SOURCE_DRAWING_ID,
            "drawing_number": "009x",
            "revision": "A",
            "page_number": 9,
            "detail_reference": "VIEW B-B",
            "quantity": 4, "diameter_mm": 22.0,
            "centres": [[85.0, 45.0], [255.0, 45.0], [85.0, 135.0], [255.0, 135.0]],
            "chain_along_length_mm": [85.0, 170.0, 85.0],
            "chain_along_width_mm": [45.0, 90.0, 45.0],
            "plate_along_length_mm": 340.0, "plate_along_width_mm": 180.0,
        },
    },
    TASK_PROVIDE_CONNECTION_IDENTITY: _AN_C,
}


def _c_resolutions(group):
    return [
        HumanResolution(
            task.task_id, task.task_type, task.answer_type,
            copy.deepcopy(_C_ANSWERS[task.task_type]),
            evidence=(_C_EVIDENCE if task.task_type in
                      (TASK_PROVIDE_PLATE, TASK_PROVIDE_HOLE_DIAMETER)
                      else "HUMAN-SUPPLIED TEST DATA (Selby page-9 VIEW B-B fixture)"),
        )
        for task in group.tasks
    ]


def _rev0_workflow_three(joint: _JointStore, *, page9_mutator=None):
    page5 = selby._page5_capture()
    page9 = _page9_capture()
    if page9_mutator is not None:
        page9_mutator(page9)
    marks = tuple(dict.fromkeys(
        [m["mark"] for m in page5["raw_members"]]
        + [m["mark"] for m in page9["raw_members"]]))
    aa5 = next(c for c in page5["raw_connections"]
               if c["detail_reference"] == "VIEW A-A")
    bb5 = next(c for c in page5["raw_connections"]
               if c["detail_reference"] == "VIEW B-B")
    bb9 = next(c for c in page9["raw_connections"]
               if c["detail_reference"] == "VIEW B-B")
    entries = [
        {**entry, "page_num": page_spec["page"],
         "source_drawing_number": page_spec["capture"].get("drawing_number"),
         "source_revision": page_spec["capture"].get("revision")}
        for entry, page_spec in (
            (aa5, {"page": 5, "capture": page5}),
            (bb5, {"page": 5, "capture": page5}),
            (bb9, {"page": 9, "capture": page9}),
        )
    ]
    full = selby.intake_page_extractions(
        [page5, page9], project_id=selby.JOURNEY_PROJECT_ID,
        source_drawing_id=selby.JOURNEY_SOURCE_DRAWING_ID,
        known_member_marks=marks, drawing_set_page_count=selby.SELBY_PAGE_COUNT)
    scoped = selby.create_project_connection_collection(
        entries, project_id=selby.JOURNEY_PROJECT_ID,
        source_drawing_id=selby.JOURNEY_SOURCE_DRAWING_ID,
        known_member_marks=marks)
    intake = dataclasses.replace(full, collection=scoped)
    initial = selby.evaluate_project_for_automation(scoped, intake=intake)
    built = selby.build_exception_resolution_package(
        initial, scoped, member_rows=_MEMBER_ROWS)
    groups = {group.review_package_id: group for group in built.connection_tasks}
    workflow = selby.workflow_module.start_project_workflow(
        scoped, intake=intake, member_rows=_MEMBER_ROWS,
        member_placements=_MEMBER_PLACEMENTS,
        section_matcher=selby._Matcher(), plate_joint_reader=joint.read)
    collection = dataclasses.replace(
        scoped, project_id=PROJECT,
        source_document_sha256=selby.SOURCE_DOCUMENT_SHA256)
    workflow = dataclasses.replace(
        workflow, project_id=PROJECT, _collection=collection)
    addressed = {}
    for package_id in groups:
        candidate = next(
            c for c in scoped.candidates if c.review_package_id == package_id)
        extraction = candidate.package.extraction
        addressed[(extraction.source_page, extraction.detail_reference)] = package_id
    return workflow, groups, addressed


def _page9_issue():
    return dataclasses.replace(
        selby.SELBY_SHEET_005_REV_A_ISSUE,
        drawing_number="009x",
        citation="SELBY-C1136 sheet 009x rev A, page 9, VIEW B-B")


def _request(*, expected_revision, resolutions, single_parts, scope, page_number,
             weld_requirement=None):
    page9 = page_number == 9
    return resolution.ResolutionRequest(
        expected_revision=expected_revision,
        resolutions=tuple(two._with_frame(entry) for entry in resolutions),
        single_part_member_marks=tuple(single_parts),
        engineering_limitations=tuple(selby.UNVERIFIED_ITEMS),
        scope_package_ids=tuple(scope),
        source_issue=(_page9_issue() if page9
                      else selby.SELBY_SHEET_005_REV_A_ISSUE),
        source_material_list=(None if page9 else selby.SOURCE_MATERIAL_LIST),
        general_notes=(() if page9 else tuple(selby.GENERAL_NOTES)),
        general_notes_source=(None if page9 else selby.GENERAL_NOTES_SOURCE),
        drawing_date=selby.SOURCE_ISSUE_DATE,
        # The page-9 VIEW B-B is a two-member assembly, and a source-supported project
        # display name is printable only on the multi-member sheet path. Supplying it
        # here would be refused by the resolver, so it is honestly NOT supplied for C.
        project_name=(None if page9 else selby.SOURCE_PROJECT_NAME),
        reviewed_weld_requirement=weld_requirement,
    )


def _a_source_paths(a_id):
    segment = connection_artifact_segment(a_id, INSTANCE, 1)
    return [
        durable_object_path(OWNER, PROJECT, segment),
        durable_single_part_object_path(
            OWNER, PROJECT, segment, _AN_A, "PL008"),
        durable_single_part_object_path(
            OWNER, PROJECT, segment, _AN_A, "CL004"),
    ]


def _b_source_paths(b_id):
    segment = connection_artifact_segment(b_id, INSTANCE, 2)
    return [
        durable_object_path(OWNER, PROJECT, segment),
        durable_single_part_object_path(
            OWNER, PROJECT, segment, _AN_B, "005"),
        durable_single_part_object_path(
            OWNER, PROJECT, segment, _AN_B, "PL018"),
        durable_single_part_object_path(
            OWNER, PROJECT, segment, _AN_B, "PL032"),
        durable_single_part_object_path(
            OWNER, PROJECT, segment, _AN_B, "PL025"),
    ]


def _c_source_paths(c_id):
    segment = connection_artifact_segment(c_id, INSTANCE, 3)
    return [
        durable_object_path(OWNER, PROJECT, segment),
        durable_single_part_object_path(
            OWNER, PROJECT, segment, _AN_C, "009X"),
    ]


def _drive_three(monkeypatch, root, *, before_third=None,
                 third_weld_requirement=None, page9_mutator=None):
    """A -> B -> C, deleting each earlier local root before the next request."""
    joint = _JointStore()
    workflow0, groups, addressed = _rev0_workflow_three(
        joint, page9_mutator=page9_mutator)
    two._install.workflow0 = workflow0
    store = two._Store()
    store.seed(workflow0)
    pointer = two._Pointer()
    storage = _Storage()
    artifacts = _ArtifactClient(storage)
    claim = two._install(monkeypatch, store, pointer, artifacts)
    a_id = addressed[(5, "VIEW A-A")]
    b_id = addressed[(5, "VIEW B-B")]
    c_id = addressed[(9, "VIEW B-B")]
    roots = {1: root / "request-1", 2: root / "request-2", 3: root / "request-3"}
    for path in roots.values():
        path.mkdir()

    first = resolution.resolve_production_connection(
        binding=two._binding(), package_id=a_id,
        request=_request(
            expected_revision=0, resolutions=selby._aa_resolutions(groups[a_id]),
            single_parts=("PL008", "CL004"), scope=(a_id,), page_number=5),
        artifact_client=artifacts, review_client=store, claim_client=None,
        pointer_client=None, section_matcher=selby._Matcher(),
        repository=store, history=None, working_dir=roots[1])
    assert sorted(str(path) for path in roots[1].glob("**/*.pdf"))
    uploads_after_first = len(storage.uploads)
    downloads_after_first = len(storage.downloads)

    # C's reviewed plate-joint decision is recorded after A exists; it supersedes A's
    # PL008 decision only for the connection that is re-evaluated (C).
    joint.add("PL008", "009X", 1)
    shutil.rmtree(roots[1])
    assert not roots[1].exists()
    assert not (roots[2] / PROJECT).exists()

    second = resolution.resolve_production_connection(
        binding=two._binding(), package_id=b_id,
        request=_request(
            expected_revision=1,
            resolutions=selby._journey_reviewer_resolutions(groups[b_id]),
            single_parts=("005", "PL018", "PL032", "PL025"),
            scope=(a_id, b_id), page_number=5),
        artifact_client=artifacts, review_client=store, claim_client=None,
        pointer_client=None, section_matcher=selby._Matcher(),
        repository=store, history=None, working_dir=roots[2])
    uploads_after_second = len(storage.uploads)
    downloads_after_second = len(storage.downloads)
    shutil.rmtree(roots[2])
    assert not roots[2].exists()
    assert not (roots[3] / PROJECT).exists()
    if before_third is not None:
        before_third(store=store, a_id=a_id, b_id=b_id, c_id=c_id, storage=storage)

    third = resolution.resolve_production_connection(
        binding=two._binding(), package_id=c_id,
        request=_request(
            expected_revision=2, resolutions=_c_resolutions(groups[c_id]),
            single_parts=("009X",), scope=(a_id, b_id, c_id), page_number=9,
            weld_requirement=third_weld_requirement),
        artifact_client=artifacts, review_client=store, claim_client=None,
        pointer_client=None, section_matcher=selby._Matcher(),
        repository=store, history=None, working_dir=roots[3])
    assert not roots[1].exists() and not roots[2].exists()
    return types.SimpleNamespace(
        first=first, second=second, third=third, store=store, pointer=pointer,
        storage=storage, claim=claim, a_id=a_id, b_id=b_id, c_id=c_id,
        roots=roots, uploads_after_first=uploads_after_first,
        uploads_after_second=uploads_after_second,
        downloads_after_first=downloads_after_first,
        downloads_after_second=downloads_after_second)


def _stage(store, revision, package_id):
    row = next(row for row in store.items
               if row["review_revision"] == revision
               and row["review_package_id"] == package_id)
    return copy.deepcopy(row["evidence"][STAGE_EVIDENCE_KEY])


def test_three_connections_resolve_across_three_requests(monkeypatch, tmp_path):
    outcome = _drive_three(monkeypatch, tmp_path)
    assert outcome.first.decision == "AUTO"
    assert outcome.second.decision == "AUTO"
    assert outcome.third.decision == "AUTO"
    assert [header["review_revision"] for header in outcome.store.headers] == [0, 1, 2, 3]
    assert len(outcome.claim.acquires) == 3
    assert len(outcome.claim.releases) == 3
    assert len(outcome.pointer.calls) == 3
    # Each request resumed the persisted chain from the preceding request.
    assert (1, INSTANCE) in outcome.store.reads
    assert (2, INSTANCE) in outcome.store.reads


def test_the_third_request_composes_ten_artifacts_from_durable_sources(
        monkeypatch, tmp_path):
    outcome = _drive_three(monkeypatch, tmp_path)
    package = outcome.third.package
    assert package["status"] == "READY", (
        package.get("reason_code"), package.get("failures"), package.get("reason"))
    assert package["delivery_status"] == "COMPLETE"
    assert package["acceptance_status"] == "ACCEPTED"
    assert package["failures"] == []
    artifacts = package["artifacts"]
    assert len(artifacts) == 10
    assert [artifact["drawing_number"] for artifact in artifacts] == [
        "STEELSPEC-001", "STEELSPEC-001-2", "STEELSPEC-001-3",
        "STEELSPEC-002", "STEELSPEC-002-2", "STEELSPEC-002-3",
        "STEELSPEC-002-4", "STEELSPEC-002-5",
        "STEELSPEC-003", "STEELSPEC-003-2",
    ]
    for artifact in artifacts:
        assert artifact["uploaded"] is True
        assert artifact["sha256"] == hashlib.sha256(
            outcome.storage.objects[artifact["durable_path"]]).hexdigest()

    # Request 2 recovered A; request 3 recovered A and B, in workflow order.
    assert outcome.storage.downloads[outcome.downloads_after_first:
                                     outcome.downloads_after_second] == [
        ("fabrication-drawings", path) for path in _a_source_paths(outcome.a_id)]
    assert outcome.storage.downloads[outcome.downloads_after_second:] == [
        ("fabrication-drawings", path)
        for path in _a_source_paths(outcome.a_id) + _b_source_paths(outcome.b_id)]

    # Request 3 stored C's two source artifacts and the ten package drawings; it never
    # re-uploaded A's or B's source artifacts.
    third_uploads = [
        path for path, _content, _options
        in outcome.storage.uploads[outcome.uploads_after_second:]]
    assert all(path in third_uploads for path in _c_source_paths(outcome.c_id))
    assert not any(path in third_uploads for path in (
        _a_source_paths(outcome.a_id) + _b_source_paths(outcome.b_id)))
    assert len(third_uploads) == 12


def test_every_drawing_is_attributed_to_its_connection_and_producing_revision(
        monkeypatch, tmp_path):
    outcome = _drive_three(monkeypatch, tmp_path)
    manifest = outcome.third.package["manifest"]
    drawings = {drawing["drawing_number"]: drawing for drawing in manifest["drawings"]}
    assert len(drawings) == 10

    expected = {
        "STEELSPEC-001": (outcome.a_id, _AN_A, 5, "VIEW A-A", None),
        "STEELSPEC-001-2": (outcome.a_id, _AN_A, 5, "VIEW A-A", "PL008"),
        "STEELSPEC-001-3": (outcome.a_id, _AN_A, 5, "VIEW A-A", "CL004"),
        "STEELSPEC-002": (outcome.b_id, _AN_B, 5, "VIEW B-B", None),
        "STEELSPEC-002-2": (outcome.b_id, _AN_B, 5, "VIEW B-B", "005"),
        "STEELSPEC-002-3": (outcome.b_id, _AN_B, 5, "VIEW B-B", "PL018"),
        "STEELSPEC-002-4": (outcome.b_id, _AN_B, 5, "VIEW B-B", "PL032"),
        "STEELSPEC-002-5": (outcome.b_id, _AN_B, 5, "VIEW B-B", "PL025"),
        "STEELSPEC-003": (outcome.c_id, _AN_C, 9, "VIEW B-B", None),
        "STEELSPEC-003-2": (outcome.c_id, _AN_C, 9, "VIEW B-B", "009X"),
    }
    for drawing_number, (package_id, connection_id, page, detail, mark) in expected.items():
        drawing = drawings[drawing_number]
        assert drawing["connection_id"] == connection_id
        assert drawing["audit"]["package_id"] == package_id
        assert drawing["audit"]["drawing_evidence"]["detail_reference"] == detail
        assert drawing["audit"]["drawing_evidence"]["source_page"] == page
        if mark is None:
            assert "artifact_kind" not in drawing
            assert "piece_mark" not in drawing
        else:
            assert drawing["artifact_kind"] == "SINGLE_PART"
            assert drawing["piece_mark"] == mark

    # Each connection's OWN stage names the revision that produced it.
    stages = {
        "A": _stage(outcome.store, 1, outcome.a_id),
        "B": _stage(outcome.store, 2, outcome.b_id),
        "C": _stage(outcome.store, 3, outcome.c_id),
    }
    for key, revision, paths, connection_id in (
            ("A", 1, _a_source_paths(outcome.a_id), _AN_A),
            ("B", 2, _b_source_paths(outcome.b_id), _AN_B),
            ("C", 3, _c_source_paths(outcome.c_id), _AN_C)):
        stage = stages[key]
        assert stage["binding"]["review_revision"] == revision
        assert stage["processed_revision"] == revision
        assert stage["binding"]["connection_id"] == connection_id
        assert [entry["durable_path"] for entry in stage["durable_artifacts"]] == paths

    # The revision-3 snapshot keeps every connection at its producing revision.
    snapshot = outcome.store.load_review_snapshot(PROJECT, 3)
    by_package = {item.review_package_id: item for item in snapshot.items}
    assert by_package[outcome.a_id].last_processed_revision == 1
    assert by_package[outcome.b_id].last_processed_revision == 2
    assert by_package[outcome.c_id].last_processed_revision == 3
    assert by_package[outcome.a_id].durable_artifact_path == (
        _a_source_paths(outcome.a_id)[0])
    assert by_package[outcome.b_id].durable_artifact_path == (
        _b_source_paths(outcome.b_id)[0])
    assert by_package[outcome.c_id].durable_artifact_path == (
        _c_source_paths(outcome.c_id)[0])

    # Scope, provenance and limitations are preserved in the final package.
    assert manifest["scope"]["package_ids"] == [
        outcome.a_id, outcome.b_id, outcome.c_id]
    assert manifest["scope"]["excluded_package_ids"] == []
    assert manifest["scope"]["project_wide_acceptance"] is False
    assert outcome.third.scope_package_ids == (
        outcome.a_id, outcome.b_id, outcome.c_id)
    assert outcome.third.excluded_connections == ()
    assert manifest["readiness"]["engineering_approved"] is False
    assert manifest["readiness"]["fabrication_ready"] is False
    limitations = tuple(outcome.third.package["limitations"])
    assert limitations == (resolution.PRODUCTION_PACKAGE_LIMITATION,
                           *selby.UNVERIFIED_ITEMS)
    provenance = outcome.third.package["provenance"]
    assert provenance["limitation_completeness"] == (
        resolution.LIMITATION_COMPLETENESS_NOT_CLAIMED)
    assert provenance["fabricator_acceptance"] == (
        resolution.FABRICATOR_ACCEPTANCE_NOT_RUN)
    assert provenance["source_issue_identity"] in (
        "SUPPLIED", "SUPPLIED_REVIEWER_ATTESTED_SERVER_HASH_BOUND")
    assert provenance["source_document_sha256"] == (
        "SUPPLIED_REVIEWER_ATTESTED_SERVER_HASH_BOUND")
    assert provenance["source_material_list"] == "NOT_SUPPLIED"
    assert provenance["project_name"] == "NOT_SUPPLIED"


def test_the_pointer_observation_is_per_connection_and_survives_overwrites(
        monkeypatch, tmp_path):
    outcome = _drive_three(monkeypatch, tmp_path)

    a_at_two = _stage(outcome.store, 2, outcome.a_id)
    a_attestation = a_at_two[POINTER_ATTESTATION_KEY]
    assert a_attestation["connection_id"] == _AN_A
    assert a_attestation["review_package_id"] == outcome.a_id
    assert a_attestation["producing_revision"] == 1
    assert a_attestation["observed_at_revision"] == 2
    assert a_attestation["durable_path"] == _a_source_paths(outcome.a_id)[0]
    assert a_attestation["observation"] == "PROJECT_POINTER_EQUALS_DURABLE_PATH"

    # Revision 3 carries A's observation verbatim and adds B's; C is addressed and has
    # no observation yet (its pointer write happens after its revision commits).
    assert _stage(outcome.store, 3, outcome.a_id)[POINTER_ATTESTATION_KEY] == a_attestation
    b_attestation = _stage(outcome.store, 3, outcome.b_id)[POINTER_ATTESTATION_KEY]
    assert b_attestation["connection_id"] == _AN_B
    assert b_attestation["producing_revision"] == 2
    assert b_attestation["observed_at_revision"] == 3
    assert b_attestation["durable_path"] == _b_source_paths(outcome.b_id)[0]
    assert POINTER_ATTESTATION_KEY not in _stage(outcome.store, 3, outcome.c_id)

    # The observation is historical: the project's CURRENT pointer names C, not A or B.
    assert outcome.pointer.current == _c_source_paths(outcome.c_id)[0]


def test_a_missing_prior_observation_fails_closed(monkeypatch, tmp_path):
    def remove_a_attestation(*, store, a_id, b_id, c_id, storage):
        row = next(row for row in store.items
                   if row["review_revision"] == 2
                   and row["review_package_id"] == a_id)
        row["evidence"][STAGE_EVIDENCE_KEY].pop(POINTER_ATTESTATION_KEY)

    outcome = _drive_three(
        monkeypatch, tmp_path, before_third=remove_a_attestation)
    package = outcome.third.package
    assert package["status"] == "NOT_ATTEMPTED"
    assert package["reason_code"] == "PACKAGE_POINTER_ATTESTATION_MISSING"
    assert package["artifacts"] == []
    assert outcome.storage.downloads[outcome.downloads_after_second:] == []
    assert len(outcome.store.headers) == 4


def test_a_conflicting_prior_observation_fails_closed(monkeypatch, tmp_path):
    def corrupt_a_attestation(*, store, a_id, b_id, c_id, storage):
        row = next(row for row in store.items
                   if row["review_revision"] == 2
                   and row["review_package_id"] == a_id)
        row["evidence"][STAGE_EVIDENCE_KEY][
            POINTER_ATTESTATION_KEY]["durable_path"] = _b_source_paths(b_id)[0]

    outcome = _drive_three(
        monkeypatch, tmp_path, before_third=corrupt_a_attestation)
    package = outcome.third.package
    assert package["status"] == "NOT_ATTEMPTED"
    assert package["reason_code"] in (
        "PACKAGE_POINTER_ATTESTATION_MISSING",
        "PACKAGE_ARTIFACT_REFERENCE_MISMATCH",
    )
    assert package["artifacts"] == []
    assert outcome.storage.downloads[outcome.downloads_after_second:] == []


def test_a_missing_durable_prior_object_fails_closed(monkeypatch, tmp_path):
    def lose_b_primary(*, store, a_id, b_id, c_id, storage):
        storage.missing.add(_b_source_paths(b_id)[0])

    outcome = _drive_three(monkeypatch, tmp_path, before_third=lose_b_primary)
    package = outcome.third.package
    assert package["status"] == "NOT_ATTEMPTED"
    assert package["reason_code"] == "PACKAGE_ARTIFACT_NOT_FOUND"
    assert package["artifacts"] == []


def test_a_tampered_durable_prior_object_fails_closed(monkeypatch, tmp_path):
    def corrupt_b_sheet(*, store, a_id, b_id, c_id, storage):
        storage.corrupt[_b_source_paths(b_id)[2]] = b"%PDF-1.4\ntampered\n"

    outcome = _drive_three(monkeypatch, tmp_path, before_third=corrupt_b_sheet)
    package = outcome.third.package
    assert package["status"] == "NOT_ATTEMPTED"
    assert package["reason_code"] == "PACKAGE_ARTIFACT_SHA256_MISMATCH"
    assert package["artifacts"] == []


def test_a_stale_third_request_is_refused_before_any_write(monkeypatch, tmp_path):
    outcome = _drive_three(monkeypatch, tmp_path)
    headers = [header["review_revision"] for header in outcome.store.headers]
    uploads = len(outcome.storage.uploads)
    with pytest.raises(ResumptionRefused) as refused:
        resolution.resolve_production_connection(
            binding=two._binding(), package_id=outcome.c_id,
            request=_request(
                expected_revision=1, resolutions=(),
                single_parts=("009X",),
                scope=(outcome.a_id, outcome.b_id, outcome.c_id), page_number=9),
            artifact_client=outcome.storage and _ArtifactClient(outcome.storage),
            review_client=outcome.store, claim_client=None, pointer_client=None,
            section_matcher=selby._Matcher(), repository=outcome.store,
            history=None, working_dir=outcome.roots[3])
    assert refused.value.code == "RESUMPTION_EXPECTED_REVISION_STALE"
    assert [header["review_revision"] for header in outcome.store.headers] == headers
    assert len(outcome.storage.uploads) == uploads


PAGE9_WELD_REQUIREMENT = WeldRequirement(
    weld_type="fillet", size_mm=6.0, all_round=True, default_scope=True,
    source_drawing=selby.JOURNEY_SOURCE_DRAWING_ID, source_page=9,
    source_notes_block="SELBY-C1136 sheet 009x rev A, page 9, notes block")

PAGE9_WELD_NOTE = (
    "WELD REQUIRED: FILLET 6 mm, ALL ROUND, UNLESS NOTED OTHERWISE — "
    "GENERAL SOURCE REQUIREMENT, NOT A LOCATED WELD")


def _artifact_text(stage) -> str:
    reader = PdfReader(stage["acceptance"]["verified_artifact"])
    return " ".join((reader.pages[0].extract_text() or "").split())


@selby.needs_source
def test_the_page9_source_states_the_general_weld_requirement():
    page9 = _page9_capture()
    bb = next(c for c in page9["raw_connections"]
              if c["detail_reference"] == "VIEW B-B")
    assert bb["welds"] == [{"type": "fillet", "size_mm": 6}]
    source_text = " ".join(
        (PdfReader(selby.find_source_document()).pages[8].extract_text() or "").split())
    assert "ALL WELDS 6 mm FWAR UNO" in source_text


@selby.needs_source
def test_the_page9_source_states_the_located_hole_feature():
    page9 = _page9_capture()
    bb = next(c for c in page9["raw_connections"]
              if c["detail_reference"] == "VIEW B-B")
    # The capture records the callout as a bolt-shaped entry: 4 x a 22 call-out.
    assert bb["bolts"] == [{"quantity": 4, "size": "22", "grade": None}]
    source_text = " ".join(
        (PdfReader(selby.find_source_document()).pages[8].extract_text() or "").split())
    assert "4 X 22" in source_text
    assert "85 170 85" in source_text
    assert "45 90 45" in source_text
    assert "180X20FL X 340" in source_text
    # Page 9 states no competing general hole diameter.
    assert "ALL HOLES" not in source_text
    # The reviewed centres are exactly what the source chains place, and the symmetric
    # chains make the pattern datum-independent.
    placement = resolve_hole_placement(
        PlateHoleDetail(
            quantity=4, diameter_mm=22.0,
            chain_along_length_mm=(85.0, 170.0, 85.0),
            chain_along_width_mm=(45.0, 90.0, 45.0),
            source_drawing="SELBY-C1136", source_page=9, source_note="4 X 22"),
        plate_along_length_mm=340.0, plate_along_width_mm=180.0)
    assert placement.resolved is True
    assert placement.datum_independent is True
    assert set(placement.centres) == {
        (85.0, 45.0), (255.0, 45.0), (85.0, 135.0), (255.0, 135.0)}


def test_the_page9_hole_feature_reaches_the_connection_drawing(
        monkeypatch, tmp_path):
    outcome = _drive_three(
        monkeypatch, tmp_path, third_weld_requirement=PAGE9_WELD_REQUIREMENT)
    assert outcome.third.package["status"] == "READY"
    stage = _stage(outcome.store, 3, outcome.c_id)
    text = _artifact_text(stage)
    assert "HOLE FEATURE: 4 × Ø22 PLATE VOID — NOT BOLT HARDWARE" in text
    assert "NOT A DRILLING INSTRUCTION" in text
    assert "HOLE FEATURE CENTRES (L,W):" in text
    assert "(85,45) (255,45) (85,135) (255,135)" in text
    assert "HOLE FEATURE SOURCE: SELBY-C1136 PAGE 9" in text
    # It is a plate void, not bolt hardware and not a drilling instruction.
    assert "BOLTS:" not in text
    assert "M22" not in text
    assert "GRADE" not in text
    assert "DRILL " not in text

    # The four visible circles are drawn at the reviewed plate-frame centres, in the
    # same measured geometry the feature row states.
    page = PdfReader(stage["acceptance"]["verified_artifact"]).pages[0]
    content = page.get_contents().get_data()
    visible = [circle for circle in _circle_paths_with_style(content)
               if not circle.dashed]
    pt_per_mm = 72 / 25.4
    origin_x, origin_y = CROSS_SECTION_ORIGIN_MM
    scale = CONNECTION_DETAIL_SINGLE_SCALE
    expected = {
        ((origin_x + along_width * scale) * pt_per_mm,
         (origin_y + along_length * scale) * pt_per_mm)
        for along_length, along_width in (
            (85, 45), (255, 45), (85, 135), (255, 135))
    }
    matched = [
        circle for circle in visible
        if any(abs(circle.centre_x - x) < 0.02 and abs(circle.centre_y - y) < 0.02
               for x, y in expected)
    ]
    assert len(matched) == 4
    assert all(abs(circle.radius - 11.0 * scale * pt_per_mm) < 0.02
               for circle in matched)

    drawing = next(
        entry for entry in outcome.third.package["manifest"]["drawings"]
        if entry["drawing_number"] == "STEELSPEC-003")
    assert drawing["audit"]["drawing_evidence"]["source_page"] == 9
    assert drawing["audit"]["drawing_evidence"]["detail_reference"] == "VIEW B-B"


def test_no_reviewed_centres_produces_no_located_hole_feature():
    class _Connection:
        plate_hole_centres = None
        holes_state = None
        source_refs = [{"drawing_id": "SELBY-C1136", "page": 9}]

    class _Hole:
        diameter = 22.0

    # A hole pattern whose location was never reviewed is never given a located row.
    assert _reviewed_hole_feature_lines(_Connection(), [_Hole()]) == ()


def test_a_non_closing_or_asymmetric_chain_places_no_holes():
    non_closing = PlateHoleDetail(
        quantity=4, diameter_mm=22.0,
        chain_along_length_mm=(85.0, 170.0, 86.0),
        chain_along_width_mm=(45.0, 90.0, 45.0),
        source_drawing="SELBY-C1136", source_page=9, source_note="4 X 22")
    refused = resolve_hole_placement(
        non_closing, plate_along_length_mm=340.0, plate_along_width_mm=180.0)
    assert refused.resolved is False
    assert refused.centres == ()

    asymmetric = PlateHoleDetail(
        quantity=4, diameter_mm=22.0,
        chain_along_length_mm=(80.0, 170.0, 90.0),
        chain_along_width_mm=(45.0, 90.0, 45.0),
        source_drawing="SELBY-C1136", source_page=9, source_note="4 X 22",
        datum_origin=None)
    refused = resolve_hole_placement(
        asymmetric, plate_along_length_mm=340.0, plate_along_width_mm=180.0)
    assert refused.resolved is False
    assert refused.centres == ()


def test_a_mixed_diameter_hole_set_is_not_labelled_as_one_feature():
    class _Connection:
        plate_hole_centres = ((85.0, 45.0), (255.0, 45.0))
        holes_state = None
        source_refs = [{"drawing_id": "SELBY-C1136", "page": 9}]

    class _Hole:
        def __init__(self, diameter):
            self.diameter = diameter

    assert _reviewed_hole_feature_lines(
        _Connection(), [_Hole(22.0), _Hole(18.0)]) == ()


def test_a_located_feature_without_a_source_reference_has_no_source_row():
    class _Connection:
        plate_hole_centres = ((85.0, 45.0),)
        holes_state = None
        source_refs = []

    class _Hole:
        diameter = 22.0

    lines = _reviewed_hole_feature_lines(_Connection(), [_Hole()])
    assert any(line.startswith("HOLE FEATURE:") for line in lines)
    assert not any(line.startswith("HOLE FEATURE SOURCE:") for line in lines)


def test_the_page9_weld_requirement_reaches_the_connection_drawing(
        monkeypatch, tmp_path):
    outcome = _drive_three(
        monkeypatch, tmp_path, third_weld_requirement=PAGE9_WELD_REQUIREMENT)
    assert outcome.third.package["status"] == "READY"
    stage = _stage(outcome.store, 3, outcome.c_id)
    text = _artifact_text(stage)
    # The reviewed source requirement is exposed, exactly once, with its source.
    assert text.count("WELD REQUIRED:") == 1
    assert PAGE9_WELD_NOTE in text
    assert "SOURCE: SELBY-C1136 sheet 009x rev A, page 9, notes block" in text
    # The source identity reaches the same artifact.
    assert "SOURCE SHA-256" in text
    assert selby.SOURCE_DOCUMENT_SHA256 in text
    # The requirement locates nothing: no symbol, length, side, coordinate or joint.
    for forbidden in ("WELD SYMBOL", "WELD LENGTH", "MM LONG", "ARROW SIDE",
                      "OTHER SIDE", "WELD AT", "JOINT"):
        assert forbidden not in text
    # The package audit keeps the page/detail provenance of the drawing.
    drawing = next(
        entry for entry in outcome.third.package["manifest"]["drawings"]
        if entry["drawing_number"] == "STEELSPEC-003")
    assert drawing["audit"]["drawing_evidence"]["source_page"] == 9
    assert drawing["audit"]["drawing_evidence"]["detail_reference"] == "VIEW B-B"
    # Still not engineering approval or fabrication readiness.
    assert outcome.third.package["manifest"]["readiness"]["engineering_approved"] is False
    assert outcome.third.package["manifest"]["readiness"]["fabrication_ready"] is False


def test_the_raw_ai_weld_reading_alone_never_authorizes_the_note(
        monkeypatch, tmp_path):
    outcome = _drive_three(monkeypatch, tmp_path)
    text = _artifact_text(_stage(outcome.store, 3, outcome.c_id))
    # The capture's welds[] reading exists, but only a reviewed requirement prints.
    assert PAGE9_WELD_NOTE not in text
    assert "WELD REQUIRED:" not in text


def test_a_contradictory_weld_requirement_is_refused(monkeypatch, tmp_path):
    contradictory = dataclasses.replace(PAGE9_WELD_REQUIREMENT, size_mm=8.0)
    with pytest.raises(Exception) as refused:
        _drive_three(
            monkeypatch, tmp_path, third_weld_requirement=contradictory)
    assert "does not agree" in str(refused.value)
    assert "fillet 8" in str(refused.value)
    assert "fillet 6" in str(refused.value)


def test_a_weld_requirement_from_another_source_page_is_refused(
        monkeypatch, tmp_path):
    wrong_page = dataclasses.replace(PAGE9_WELD_REQUIREMENT, source_page=5)
    with pytest.raises(Exception) as refused:
        _drive_three(monkeypatch, tmp_path, third_weld_requirement=wrong_page)
    assert "does not bind" in str(refused.value)


def test_an_ambiguous_captured_weld_reading_is_refused(monkeypatch, tmp_path):
    def add_second_weld(page9):
        bb = next(c for c in page9["raw_connections"]
                  if c["detail_reference"] == "VIEW B-B")
        bb["welds"] = [{"type": "fillet", "size_mm": 6},
                       {"type": "fillet", "size_mm": 8}]

    with pytest.raises(Exception) as refused:
        _drive_three(
            monkeypatch, tmp_path, third_weld_requirement=PAGE9_WELD_REQUIREMENT,
            page9_mutator=add_second_weld)
    assert "fillet 6 + fillet 8" in str(refused.value)


def test_a_weld_requirement_that_names_a_location_is_refused_at_the_body():
    body = {
        "expected_revision": 0,
        "resolutions": [{
            "task_id": "probe-T01", "task_type": "COMPLETE_REVIEW",
            "answer_type": "APPROVE_REVIEW", "answer": None,
        }],
        "reviewed_weld_requirement": {
            "weld_type": "fillet", "size_mm": 6.0,
            "all_round": True, "default_scope": True,
            "source_drawing": "SELBY-C1136", "source_page": 9,
            "source_notes_block": "page 9 notes block",
            "location": "PL008 edge",
        },
    }
    with pytest.raises(resolution.ResolutionInputRefused) as refused:
        resolution.parse_resolution_request(body)
    assert "location" in str(refused.value)
    assert "never a location" in str(refused.value)


def test_a_partial_package_delivery_is_never_complete(monkeypatch, tmp_path):
    def fail_package_uploads(*, store, a_id, b_id, c_id, storage):
        # C's two source uploads are accepted; eight of the ten package drawings are.
        storage.fail_from = len(storage.uploads) + 2 + 8

    outcome = _drive_three(
        monkeypatch, tmp_path, before_third=fail_package_uploads)
    package = outcome.third.package
    assert package["status"] == "READY"
    assert package["acceptance_status"] == "ACCEPTED"
    assert package["delivery_status"] == "PARTIAL"
    assert package["reason_code"] == resolution.PACKAGE_UPLOAD_FAILED
    assert package["failures"] == [resolution.PACKAGE_UPLOAD_FAILED]
    assert [artifact["uploaded"] for artifact in package["artifacts"]] == (
        [True] * 8 + [False] * 2)
    assert len(package["artifacts"]) == 10
