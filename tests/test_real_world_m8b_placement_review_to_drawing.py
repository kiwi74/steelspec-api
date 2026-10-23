"""M8B — REVIEWED COMPONENT PLACEMENT: RECORD -> ASSEMBLY -> DRAWING -> VERIFY.

WHAT THIS PROVES
================
The M8A placement contract is usable end to end on generic, clearly synthetic fixtures:

  * a reviewer's answer records member AND plate occurrences (including a repeated mark);
  * the records validate and replay through the existing review-answer mechanism;
  * the production assembly applies every occurrence rigidly without changing local holes,
    outline or dimensions, and refuses missing/stale/ambiguous/foreign/unsatisfied cases;
  * the assembly drawing prints every occurrence and is verified by re-projecting the actual
    placed solids — altered linework or an altered/missing row fails;
  * the M63 no-placement branch now FAILS when a placement is required, is
    NOT_VERIFIABLE when the requirement is unknown, and still passes when it is positively
    not required;
  * the package manifest keeps geometry provenance and placement provenance separate and
    carries the projection's validation state.

Every mark (`SYN-*`), frame and coordinate in this file is SYNTHETIC CONTRACT DATA. The
source corpus contains no component coordinate or orientation; nothing here is a reviewed
A001/A007 decision, engineering approval or fabrication readiness. No database, Storage,
network or migration is touched.
"""
from __future__ import annotations

import dataclasses
from pathlib import Path

import cadquery as cq
import pytest
from pypdf import PdfReader

from app.cad_engine.assembly_placement_geometry import (
    CONTACT_GAP,
    CONTACT_OVERLAP,
    apply_component_placement,
)
from app.cad_engine.component_placements import (
    ANSWER_COMPONENT_PLACEMENTS_VALUE,
    COMPONENT_KIND_MEMBER,
    COMPONENT_KIND_PLATE,
    PLACEMENT_PROBLEM_DUPLICATE,
    PLACEMENT_PROBLEM_MISSING,
    AssemblyComponentPlacement,
    ComponentContactReference,
    component_placement_answers_from_tasks,
    component_placements_from_answer,
    project_component_placements,
)
from app.cad_engine.drawing_dispatch import (
    OUTPUT_STATUS_GENERATED,
    dispatch_reviewed_placement_drawing,
)
from app.cad_engine.drawing_output_verification import (
    CHECK_ATTACHMENT_PLACEMENT_VERIFIABLE,
    CHECK_COMPONENT_PLACEMENT_VERIFIABLE,
    CHECK_FAILED,
    CHECK_NOT_VERIFIABLE_FROM_ARTIFACT,
    CHECK_PASSED,
    VERIFICATION_STATUS_FAILED,
    VERIFICATION_STATUS_NOT_VERIFIABLE,
    VERIFICATION_STATUS_VERIFIED,
    verify_drawing_artifact,
    verify_reviewed_placement_drawing,
)
from app.cad_engine.exception_resolution import (
    ANSWER_COMPONENT_PLACEMENTS_VALUE as ANSWER_FROM_CONTRACT,
    TASK_PROVIDE_COMPONENT_PLACEMENTS,
)
from app.cad_engine.fabrication_package import (
    FabricationDrawingPackage,
    FabricationPackageSummary,
    PACKAGE_STATUS_READY,
    _manifest_projection,
)
from app.cad_engine.interface import GeneratedMemberGeometry
from app.cad_engine.reviewed_connection_drawing_gate import (
    generate_fabrication_drawing_from_reviewed_assembly,
)
from app.cad_engine.reviewed_placement_assembly import (
    LocalComponent,
    PLACEMENT_REFUSED_INCOMPLETE,
    build_reviewed_placement_assembly,
    placement_sheet_rows,
)
from app.cad_engine.errors import GeometryValidationError
from tests.test_reviewed_connection_assembly import _build_primary_assembly

PROJECT_ID = "PROJ-M8B-SYNTHETIC"
ASSEMBLY_ID = "SYN-A001"
FRAME = "FRAME-M8B-SYNTHETIC"
CITATION = "SYNTHETIC M8B CONTRACT VALUE — not a reviewed drawing decision"
M1 = "MEMBER:SYN-M1"
P1 = "PLATE:SYN-P1"
KNOWN = {M1: COMPONENT_KIND_MEMBER, P1: COMPONENT_KIND_PLATE}
EXPECTED = {M1: 2, P1: 1}


# --------------------------------------------------------------------------------------
# Synthetic records and local geometry.
# --------------------------------------------------------------------------------------
def _answer(*, plate_z: float = 505.0, member_2_x: float = 2000.0,
            contact: dict | None = None,
            include_occurrence_2: bool = True,
            duplicate: bool = False) -> dict:
    components = [
        {
            "component_id": M1, "component_kind": COMPONENT_KIND_MEMBER,
            "component_mark": "SYN-M1", "occurrence": 1,
            "decision_state": "SUPPLIED",
            "rationale": "SYNTHETIC: reviewer-supplied member placement",
            "frame_id": FRAME, "x_mm": 0.0, "y_mm": 0.0, "z_mm": 0.0,
            "rotation_x_deg": 0.0, "rotation_y_deg": 0.0, "rotation_z_deg": 0.0,
            "geometry_provenance": "HUMAN_REVIEWED", "source_citation": CITATION,
        },
        {
            "component_id": P1, "component_kind": COMPONENT_KIND_PLATE,
            "component_mark": "SYN-P1", "occurrence": 1,
            "decision_state": "SUPPLIED",
            "rationale": "SYNTHETIC: reviewer-supplied plate placement",
            "frame_id": FRAME, "x_mm": 0.0, "y_mm": 0.0, "z_mm": plate_z,
            "rotation_x_deg": 0.0, "rotation_y_deg": 0.0, "rotation_z_deg": 0.0,
            "geometry_provenance": "HUMAN_REVIEWED", "source_citation": CITATION,
            "contact": contact if contact is not None else {
                "target_component_id": M1, "target_occurrence": 1,
                "plate_face_reference": "LO", "side_label": "NEA",
            },
        },
    ]
    if include_occurrence_2:
        components.append({
            "component_id": M1, "component_kind": COMPONENT_KIND_MEMBER,
            "component_mark": "SYN-M1", "occurrence": 2,
            "decision_state": "SUPPLIED",
            "rationale": "SYNTHETIC: second occurrence of a repeated mark",
            "frame_id": FRAME, "x_mm": member_2_x, "y_mm": 0.0, "z_mm": 0.0,
            "rotation_x_deg": 0.0, "rotation_y_deg": 0.0, "rotation_z_deg": 90.0,
            "geometry_provenance": "HUMAN_REVIEWED", "source_citation": CITATION,
        })
    if duplicate:
        components.append(dict(components[0]))
    return {
        "assembly_id": ASSEMBLY_ID,
        "components": components,
    }


def _records(**kwargs) -> tuple[AssemblyComponentPlacement, ...]:
    return component_placements_from_answer(
        _answer(**kwargs), project_id=PROJECT_ID, assembly_id=ASSEMBLY_ID,
        review_revision=1, reviewer="synthetic-reviewer",
        decision_id="RP-SYN/1/PROVIDE_COMPONENT_PLACEMENTS",
        recorded_at="2026-10-23T00:00:00Z")


def _local_components() -> dict[tuple[str, int], LocalComponent]:
    member_solid = cq.Workplane("XY").box(80.0, 80.0, 1000.0)
    plate_solid = cq.Workplane("XY").box(200.0, 200.0, 10.0)
    geometry = GeneratedMemberGeometry(
        mark="SYN-M1", section_name="89X6.0SHS", section_family="SHS",
        length_mm=1000.0, solid=member_solid)
    return {
        (M1, 1): LocalComponent(
            component_id=M1, component_kind=COMPONENT_KIND_MEMBER,
            component_mark="SYN-M1", occurrence=1, local_geometry=geometry),
        (M1, 2): LocalComponent(
            component_id=M1, component_kind=COMPONENT_KIND_MEMBER,
            component_mark="SYN-M1", occurrence=2, local_geometry=geometry),
        (P1, 1): LocalComponent(
            component_id=P1, component_kind=COMPONENT_KIND_PLATE,
            component_mark="SYN-P1", occurrence=1, local_geometry=plate_solid),
    }


def _build(records=None, *, current_frame_state="CURRENT", **record_kwargs):
    return build_reviewed_placement_assembly(
        _records(**record_kwargs) if records is None else records,
        _local_components(),
        project_id=PROJECT_ID, assembly_id=ASSEMBLY_ID,
        known_components=KNOWN, expected_occurrences=EXPECTED,
        current_frame_id=FRAME, current_frame_state=current_frame_state)


def _circle_count(shape) -> int:
    return sum(1 for edge in shape.Edges() if edge.geomType() == "CIRCLE")


def _text(path: Path) -> str:
    raw = " ".join((page.extract_text() or "") for page in PdfReader(path).pages)
    return " ".join(raw.split())


# ======================================================================================
# 1. Recording and replay.
# ======================================================================================
class TestRecordingAndReplay:
    def test_a_reviewer_answer_records_member_and_plate_occurrences(self):
        records = _records()
        assert [record.occurrence for record in records] == [1, 1, 2]
        assert {record.component_kind for record in records} == {
            COMPONENT_KIND_MEMBER, COMPONENT_KIND_PLATE}
        assert all(record.placement_provenance == "HUMAN_SUPPLEMENTED" for record in records)
        assert all(record.review_revision == 1 for record in records)
        assert all(record.decision_id.endswith("PROVIDE_COMPONENT_PLACEMENTS")
                   for record in records)

    def test_the_recorded_answer_replays_from_the_task_list(self):
        answer = _answer()
        task = {
            "task_type": TASK_PROVIDE_COMPONENT_PLACEMENTS,
            "answer_type": ANSWER_FROM_CONTRACT,
            "resolution": {"answer_type": ANSWER_COMPONENT_PLACEMENTS_VALUE,
                           "answer": answer},
        }
        assert component_placement_answers_from_tasks((task,)) == (answer,)
        open_task = {
            "task_type": TASK_PROVIDE_COMPONENT_PLACEMENTS,
            "answer_type": ANSWER_FROM_CONTRACT, "resolution": None,
        }
        assert component_placement_answers_from_tasks((open_task,)) == ()

    @pytest.mark.parametrize("owned", [
        "project_id", "review_revision", "reviewer", "recorded_at", "decision_id",
        "placement_provenance",
    ])
    def test_a_server_owned_field_is_refused_in_the_answer(self, owned):
        answer = _answer()
        answer["components"][0][owned] = "CLIENT-SUPPLIED"
        with pytest.raises(ValueError, match="server-owned"):
            component_placements_from_answer(
                answer, project_id=PROJECT_ID, assembly_id=ASSEMBLY_ID)

    def test_a_duplicate_occurrence_is_refused(self):
        with pytest.raises(ValueError, match=PLACEMENT_PROBLEM_DUPLICATE):
            _records(duplicate=True)

    def test_a_component_id_must_be_its_own_namespaced_identity(self):
        answer = _answer()
        answer["components"][0]["component_id"] = "MEMBER:OTHER"
        with pytest.raises(ValueError, match="namespaced identity"):
            component_placements_from_answer(
                answer, project_id=PROJECT_ID, assembly_id=ASSEMBLY_ID)


# ======================================================================================
# 1b. The production request -> recorded answer bridge.
# ======================================================================================
class TestRequestBridge:
    def test_the_request_becomes_the_connections_recorded_answer(self):
        from types import SimpleNamespace

        from app.production_review_resolution import (
            INPUT_REFUSED_COMPONENT_PLACEMENT,
            RESOLUTION_REFUSED_COMPONENT_PLACEMENT,
            ResolutionInputRefused,
            ResolutionRouteRefused,
            _resolutions_with_reviewed_component_placements,
            _reviewed_component_placements_from_payload,
        )

        payload = {**_answer(), "evidence": "SYNTHETIC M8B source evidence"}
        placements = _reviewed_component_placements_from_payload(
            payload, "reviewed_component_placements")
        assert placements.assembly_id == ASSEMBLY_ID
        package = SimpleNamespace(connection_tasks=(SimpleNamespace(
            review_package_id="RP-SYN",
            tasks=(SimpleNamespace(
                task_id="RP-SYN-T09",
                task_type=TASK_PROVIDE_COMPONENT_PLACEMENTS,
                answer_type=ANSWER_FROM_CONTRACT),),
        ),))
        resolutions = _resolutions_with_reviewed_component_placements(
            resolutions=(), placements=placements, package_id="RP-SYN",
            exception_package=package)
        assert len(resolutions) == 1
        assert resolutions[0].task_type == TASK_PROVIDE_COMPONENT_PLACEMENTS
        assert resolutions[0].answer_type == ANSWER_COMPONENT_PLACEMENTS_VALUE
        assert resolutions[0].answer["assembly_id"] == ASSEMBLY_ID
        assert resolutions[0].evidence == "SYNTHETIC M8B source evidence"

        # The same task answered twice is a refusal, never a second application.
        with pytest.raises(ResolutionRouteRefused) as doubled:
            _resolutions_with_reviewed_component_placements(
                resolutions=(resolutions[0],), placements=placements,
                package_id="RP-SYN", exception_package=package)
        assert RESOLUTION_REFUSED_COMPONENT_PLACEMENT in str(doubled.value)

        # No placement task on the connection -> nothing to record against.
        empty = SimpleNamespace(connection_tasks=())
        with pytest.raises(ResolutionRouteRefused):
            _resolutions_with_reviewed_component_placements(
                resolutions=(), placements=placements, package_id="RP-SYN",
                exception_package=empty)

        # Missing evidence / assembly id is a request refusal.
        for broken in (
                {**_answer()},
                {**_answer(), "evidence": "   "},
                {"assembly_id": "", "components": [], "evidence": "x"},
        ):
            with pytest.raises(ResolutionInputRefused) as refusal:
                _reviewed_component_placements_from_payload(
                    broken, "reviewed_component_placements")
            assert INPUT_REFUSED_COMPONENT_PLACEMENT in str(refusal.value)


# ======================================================================================
# 2. Assembly geometry and refusals.
# ======================================================================================
class TestAssemblyGeometry:
    def test_every_occurrence_is_applied_and_repeated_marks_stay_distinct(self):
        assembly = _build()
        assert assembly.complete
        assert [component.occurrence for component in assembly.components] == [1, 2, 1]
        assert [member.mark for member in assembly.members] == ["SYN-M1 #1", "SYN-M1 #2"]
        assert len({component.component_id for component in assembly.components}) == 2
        for component in assembly.components:
            assert component.placed_volume_mm3 == pytest.approx(component.local_volume_mm3)
            assert component.placed_extents_mm == pytest.approx(component.local_extents_mm)

    def test_a_missing_required_occurrence_is_refused(self):
        records = _records(include_occurrence_2=False)
        with pytest.raises(GeometryValidationError) as error:
            _build(records)
        assert PLACEMENT_REFUSED_INCOMPLETE in str(error.value)
        assert f"{PLACEMENT_PROBLEM_MISSING}:{ASSEMBLY_ID}/{M1}/2" in str(error.value)

    def test_a_stale_frame_is_refused(self):
        with pytest.raises(GeometryValidationError, match="FRAME_NOT_CURRENT"):
            _build(current_frame_state="RETIRED")

    def test_a_foreign_project_record_is_refused(self):
        foreign = dataclasses.replace(_records()[0], project_id="PROJ-OTHER")
        with pytest.raises(GeometryValidationError, match="PROJECT_MISMATCH"):
            _build((foreign,))

    def test_an_unresolved_occurrence_is_refused(self):
        answer = _answer(include_occurrence_2=False)
        answer["components"].append({
            "component_id": M1, "component_kind": COMPONENT_KIND_MEMBER,
            "component_mark": "SYN-M1", "occurrence": 2,
            "decision_state": "UNRESOLVED",
            "rationale": "SYNTHETIC: reviewer could not establish the placement",
            "unresolved_dofs": ["x", "y", "z", "rotation_x", "rotation_y", "rotation_z"],
            "geometry_provenance": "HUMAN_REVIEWED",
        })
        records = component_placements_from_answer(
            answer, project_id=PROJECT_ID, assembly_id=ASSEMBLY_ID,
            review_revision=1, reviewer="synthetic-reviewer")
        with pytest.raises(GeometryValidationError, match="PLACEMENT_UNRESOLVED"):
            _build(records)

    def test_a_declared_contact_gap_is_refused(self):
        with pytest.raises(GeometryValidationError, match=CONTACT_GAP):
            _build(plate_z=900.0)

    def test_a_declared_contact_penetration_is_refused(self):
        with pytest.raises(GeometryValidationError, match=CONTACT_OVERLAP):
            _build(plate_z=498.0)

    def test_a_contact_target_occurrence_is_required_when_the_mark_repeats(self):
        contact = {"target_component_id": M1, "plate_face_reference": "LO"}
        with pytest.raises(GeometryValidationError, match="target occurrence is ambiguous"):
            _build(contact=contact)

    def test_a_rigid_placement_preserves_local_holes_and_outline(self):
        local = cq.Workplane("XY").box(200.0, 200.0, 10.0)
        for point in ((-60, -60), (60, -60), (-60, 60), (60, 60)):
            local = local.faces(">Z").workplane().center(*point).hole(22.0)
        depth = len(local.val().Faces())
        circle_count = _circle_count(local.val())
        record = _records()[1]
        placed = apply_component_placement(local, record)
        assert placed.placed_volume_mm3 == pytest.approx(placed.local_volume_mm3)
        assert len(placed.solid.Faces()) == depth
        assert _circle_count(placed.solid) == circle_count

    def test_local_geometry_is_never_borrowed_from_another_occurrence(self):
        local = _local_components()
        del local[(M1, 2)]
        with pytest.raises(GeometryValidationError, match="no local geometry"):
            build_reviewed_placement_assembly(
                _records(), local, project_id=PROJECT_ID, assembly_id=ASSEMBLY_ID,
                known_components=KNOWN, expected_occurrences=EXPECTED,
                current_frame_id=FRAME, current_frame_state="CURRENT")

    def test_a_mismatched_local_identity_is_refused(self):
        local = _local_components()
        local[(P1, 1)] = dataclasses.replace(
            local[(P1, 1)], component_mark="OTHER")
        with pytest.raises(GeometryValidationError, match="not the reviewed identity"):
            build_reviewed_placement_assembly(
                _records(), local, project_id=PROJECT_ID, assembly_id=ASSEMBLY_ID,
                known_components=KNOWN, expected_occurrences=EXPECTED,
                current_frame_id=FRAME, current_frame_state="CURRENT")


# ======================================================================================
# 3. Drawing and verification.
# ======================================================================================
class TestDrawingAndVerification:
    def test_the_sheet_prints_every_occurrence_and_verifies(self, tmp_path):
        assembly = _build()
        dispatch = dispatch_reviewed_placement_drawing(assembly, tmp_path)
        assert dispatch.output_status == OUTPUT_STATUS_GENERATED
        path = dispatch.generated_files[0]
        assert path.name == f"{ASSEMBLY_ID}-assembly.pdf"
        text = _text(path)
        for row in placement_sheet_rows(assembly):
            assert str(row["label"]) in text
        assert "NO SOURCE COORDINATE OR ORIENTATION EXISTS" in text
        assert "NOT ENGINEERING APPROVAL; NOT FABRICATION-READY" in text

        result = verify_reviewed_placement_drawing(dispatch, assembly=assembly)
        assert result.verification_status == VERIFICATION_STATUS_VERIFIED
        check = next(c for c in result.checks
                     if c.code == CHECK_COMPONENT_PLACEMENT_VERIFIABLE)
        assert check.status == CHECK_PASSED, check.detail

    def test_a_drawing_from_different_geometry_fails_verification(self, tmp_path):
        assembly = _build()
        dispatch = dispatch_reviewed_placement_drawing(assembly, tmp_path)
        moved = _build(member_2_x=2600.0)
        result = verify_reviewed_placement_drawing(dispatch, assembly=moved)
        assert result.verification_status == VERIFICATION_STATUS_FAILED
        check = next(c for c in result.checks
                     if c.code == CHECK_COMPONENT_PLACEMENT_VERIFIABLE)
        assert check.status == CHECK_FAILED

    def test_an_incomplete_record_set_is_never_drawn(self):
        with pytest.raises(GeometryValidationError):
            _build(_records(include_occurrence_2=False))


# ======================================================================================
# 4. The M63 no-placement branch is closed.
# ======================================================================================
class TestM63RequiredPlacement:
    @pytest.fixture(scope="class")
    def bare_assembly(self):
        return _build_primary_assembly()[0]

    def _draw(self, assembly, tmp_path, name):
        # The verifier checks the recorded filename against the manifest identity, so the
        # positive control MUST use the genuine dispatch filename. Each test has its own
        # tmp_path, so the tests cannot collide.
        path = Path(tmp_path) / f"{assembly.connection.connection_id}-fabrication.pdf"
        return generate_fabrication_drawing_from_reviewed_assembly(assembly, path)

    def test_a_required_but_absent_placement_fails(self, bare_assembly, tmp_path):
        required = dataclasses.replace(
            bare_assembly, attachment_placement_required=True)
        path = self._draw(required, tmp_path, "required")
        result = verify_drawing_artifact(
            _dispatch_for(path, required), assembly=required)
        check = next(c for c in result.checks
                     if c.code == CHECK_ATTACHMENT_PLACEMENT_VERIFIABLE)
        assert check.status == CHECK_FAILED
        assert result.verification_status == VERIFICATION_STATUS_FAILED

    def test_an_unknown_requirement_is_not_verifiable(self, bare_assembly, tmp_path):
        unknown = dataclasses.replace(
            bare_assembly, attachment_placement_required=None)
        path = self._draw(unknown, tmp_path, "unknown")
        result = verify_drawing_artifact(
            _dispatch_for(path, unknown), assembly=unknown)
        check = next(c for c in result.checks
                     if c.code == CHECK_ATTACHMENT_PLACEMENT_VERIFIABLE)
        assert check.status == CHECK_NOT_VERIFIABLE_FROM_ARTIFACT
        assert result.verification_status == VERIFICATION_STATUS_NOT_VERIFIABLE

    def test_a_genuinely_not_required_placement_still_passes(
            self, bare_assembly, tmp_path):
        not_required = dataclasses.replace(
            bare_assembly, attachment_placement_required=False)
        path = self._draw(not_required, tmp_path, "not-required")
        result = verify_drawing_artifact(
            _dispatch_for(path, not_required), assembly=not_required)
        check = next(c for c in result.checks
                     if c.code == CHECK_ATTACHMENT_PLACEMENT_VERIFIABLE)
        assert check.status == CHECK_PASSED
        assert result.verification_status == VERIFICATION_STATUS_VERIFIED

    def test_a_printed_annotation_with_no_record_fails(
            self, bare_assembly, tmp_path):
        # Draw a REAL placed assembly, then verify it against the bare assembly that carries
        # no records: the printed annotation has no evidence behind it.
        from tests.test_real_world_m63_attachment_placement_drawing import (
            _assembly_with_placements,
        )

        placed = _assembly_with_placements(bare_assembly)
        path = self._draw(placed, tmp_path, "placed")
        unplaced = dataclasses.replace(
            bare_assembly, attachment_placements=(),
            derived_connection_transform=None, attachment_placement_required=False)
        result = verify_drawing_artifact(
            _dispatch_for(path, unplaced), assembly=unplaced)
        check = next(c for c in result.checks
                     if c.code == CHECK_ATTACHMENT_PLACEMENT_VERIFIABLE)
        assert check.status == CHECK_FAILED
        assert result.verification_status == VERIFICATION_STATUS_FAILED


def _dispatch_for(path: Path, assembly):
    from app.cad_engine.drawing_dispatch import DrawingDispatchResult

    return DrawingDispatchResult(
        connection_id=assembly.connection.connection_id,
        decision="AUTO",
        output_status=OUTPUT_STATUS_GENERATED,
        requested_formats=("PDF",),
        generated_files=(path,),
        generation_error=None,
    )


# ======================================================================================
# 5. Package manifest provenance.
# ======================================================================================
class TestPackageManifest:
    def test_the_manifest_keeps_the_two_axes_and_validation_state(self):
        projection = project_component_placements(
            _records(), known_components=KNOWN, current_frame_id=FRAME,
            current_frame_state="CURRENT", assembly_id=ASSEMBLY_ID,
            expected_occurrences=EXPECTED, project_id=PROJECT_ID)
        package = FabricationDrawingPackage(
            status=PACKAGE_STATUS_READY, reason="synthetic manifest projection",
            project_id=PROJECT_ID, source_drawing_id=None, workflow_revision=1,
            acceptance_status="ACCEPTED", caller_revision=1, items=(),
            manifest_path=None,
            summary=FabricationPackageSummary(
                total_accepted_connections=0, total_drawing_artifacts=0,
                verified_artifacts=0, missing_artifacts=0, failed_artifacts=0,
                package_issues=0, final_package_status=PACKAGE_STATUS_READY,
                total_views=0),
            issues=(), manifest=(), reviewed_placements=projection.applied,
            placement_projection=projection,
        )
        block = dict(_manifest_projection(package))["reviewed_placement"]
        assert block["validation"] == {"complete": True, "problems": []}
        rows = block["components"]
        assert len(rows) == 3
        assert all(row["geometry_provenance"] == "HUMAN_REVIEWED" for row in rows)
        assert all(row["placement_provenance"] == "HUMAN_SUPPLEMENTED" for row in rows)
        assert all("never a source-derived fact" in row["statement"] for row in rows)

    def test_an_incomplete_projection_is_recorded_as_incomplete(self):
        records = _records(include_occurrence_2=False)
        projection = project_component_placements(
            records, known_components=KNOWN, current_frame_id=FRAME,
            current_frame_state="CURRENT", assembly_id=ASSEMBLY_ID,
            expected_occurrences=EXPECTED, project_id=PROJECT_ID)
        assert not projection.complete
        package = FabricationDrawingPackage(
            status=PACKAGE_STATUS_READY, reason="synthetic manifest projection",
            project_id=PROJECT_ID, source_drawing_id=None, workflow_revision=1,
            acceptance_status="ACCEPTED", caller_revision=1, items=(),
            manifest_path=None,
            summary=FabricationPackageSummary(
                total_accepted_connections=0, total_drawing_artifacts=0,
                verified_artifacts=0, missing_artifacts=0, failed_artifacts=0,
                package_issues=0, final_package_status=PACKAGE_STATUS_READY,
                total_views=0),
            issues=(), manifest=(), reviewed_placements=projection.applied,
            placement_projection=projection,
        )
        block = dict(_manifest_projection(package))["reviewed_placement"]
        assert block["validation"]["complete"] is False
        assert any(M1 in problem and "/2" in problem
                   for problem in block["validation"]["problems"])
