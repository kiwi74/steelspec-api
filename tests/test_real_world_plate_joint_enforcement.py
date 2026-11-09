"""J63J3 — 7AA ENFORCES THE PLATE-JOINT GATE: the enforcement boundary, end to end.

WHAT THIS PROVES
================
`evaluate_reviewed_connection_for_automation` — the one composition that builds an assembly from
a reviewed connection — now runs the plate-joint gate BEFORE it places any geometry. A connection
that joins a PLATE (the catalogue's own PL/FL family) to a carrier cannot reach geometry until its
joint decision is READ FROM THE STORE and found resolved:

  * no reader supplied            -> fails closed (an unreadable decision is not a decision)
  * no decision / UNRESOLVED /
    REJECTED / contradictory /
    stale / wrong carrier         -> `PLATE_JOINT_REVIEW_REQUIRED`
  * store unavailable              -> `PLATE_JOINT_STORE_UNAVAILABLE` (never an empty history)

SCOPE IS READ, NOT DECLARED. Which member is a plate comes from the CATALOGUE FAMILY of that
member's own recorded section — not from a mark like 'PL008', a drawing's proximity or a caller's
boolean. A connection that is not a plate joint is untouched.

THE LOWER BOUNDARY. The assembly builders (`build_reviewed_*_assembly`) and `place_member_geometry`
stay pure functions over already-validated inputs: no reader is opened inside them, and this file
does not add one. Dispatch is downstream of the gate — it executes an ACCEPTED permission, and a
failed gate is never accepted.

OFFLINE: the decision store is a fake reader; no database, no model, no CAD.
"""
from __future__ import annotations

import os
import types

os.environ.setdefault("SUPABASE_URL", "https://plate-joint-enforcement.test.supabase.co")
os.environ.setdefault("SUPABASE_SERVICE_ROLE_KEY", "plate-joint-enforcement-placeholder")

import pytest  # noqa: E402

from app.cad_engine.automation_gate import AUTOMATION_DECISION_AUTO  # noqa: E402
from app.cad_engine.automation_pipeline import (  # noqa: E402
    PIPELINE_GAP_ERROR_CODE,
    PIPELINE_STAGE_PLATE_JOINT,
    evaluate_reviewed_connection_for_automation,
)
from app.cad_engine.connection_review_package import (  # noqa: E402
    ConnectionReviewSupplement,
    ai_connection_to_extraction,
    create_review_package,
)
from app.cad_engine.drawing_dispatch import (  # noqa: E402
    OUTPUT_STATUS_GENERATED,
    dispatch_fabrication_drawing,
)
from app.cad_engine.fabrication_output_gate import evaluate_fabrication_output_gate  # noqa: E402
from app.cad_engine.placement import MemberPlacement  # noqa: E402
from app.cad_engine.plate_joint_readiness import (  # noqa: E402
    PLATE_JOINT_REVIEW_REQUIRED,
    PLATE_JOINT_STORE_UNAVAILABLE,
    JointDecisionRead,
    plate_marks_in_connection,
)
from app.cad_engine.reviewed_connection_specification import REVIEW_STATUS_APPROVED  # noqa: E402
from app.production_review.project_workflow_reconstruction import (  # noqa: E402
    _plate_joint_reader_from_store,
)

PROJECT = "PROJ-SELBY-008"   # the project the connection (and its decisions) belong to
CAR = "008"        # the carrier: a UB
PLATE = "PL008"    # the plate: a flat bar (catalogue family FL)
FACE = "welded across the beam's end, fillet all round"
DATUM = "measured from the beam's near end"


class _ScopeMatcher:
    """The catalogue, as far as the GATE needs it: each token's FAMILY, and nothing else."""

    def __init__(self, families):
        self._families = families

    def match(self, token):
        family = self._families.get(str(token).strip())
        return {"name": str(token).strip(), "family": family} if family else None


def _matcher(*, plate_family="FL"):
    return _ScopeMatcher({"310UB40": "UB", "180X20FL": plate_family})


def _member_rows():
    return {
        CAR: {"mark": CAR, "section_name": "310UB40", "length_mm": 5017.0},
        PLATE: {"mark": PLATE, "section_name": "180X20FL", "length_mm": 340.0},
    }


def _placements():
    return {CAR: MemberPlacement(), PLATE: MemberPlacement(x=0.0, y=0.0, z=5017.0)}


def _package():
    extraction = ai_connection_to_extraction({
        "detail_reference": "VIEW A-A", "grid_reference": None,
        "connects_members": [CAR, PLATE], "connection_type": "bolted and welded",
        "bolts": [{"quantity": 4, "size": "22mm holes", "grade": None}],
        "plates": [{"type": "end_plate", "thickness_mm": 20, "width_mm": 180, "depth_mm": 340}],
        "welds": [{"type": "fillet", "size_mm": 6}], "confidence": 82,
    }, project_id=PROJECT, source_page=8)
    supplement = ConnectionReviewSupplement(
        connection_id="CONN-SELBY-008", review_status=REVIEW_STATUS_APPROVED,
        connected_member_marks=[CAR, PLATE], position="END",
        plate={"type": "end_plate", "thickness_mm": 20.0, "width_mm": 180.0, "depth_mm": 340.0},
        holes={"quantity": 4, "diameter_mm": 22.0, "vertical_spacing_mm": 90.0,
               "horizontal_spacing_mm": 170.0},
        location={"x": 0.0, "y": 0.0, "z": 5017.0, "rotation_x": 0.0, "rotation_y": 0.0,
                  "rotation_z": 0.0},
        attachments=[{"member_mark": CAR, "surface_reference": "END"},
                     {"member_mark": PLATE, "surface_reference": "START"}],
    )
    return create_review_package(extraction, supplement, known_member_marks=(CAR, PLATE))


def _row(**overrides):
    row = {"project_id": PROJECT, "plate_mark": PLATE, "carrier_mark": CAR,
           "decision_kind": "RESOLVED_HUMAN", "rationale": "read off sheet 008 VIEW A-A",
           "joint_face_statement": FACE, "datum_statement": DATUM, "datum_offset_mm": None,
           "evidence_document_id": None, "evidence_page": None, "review_revision": 0}
    row.update(overrides)
    return row


def _reader(*rows, store_read=True):
    return lambda plate: JointDecisionRead(decisions=tuple(rows), store_read=store_read)


_UNSET = object()


def _run(*, reader=_UNSET, rows=None, matcher=None):
    return evaluate_reviewed_connection_for_automation(
        _package(), member_rows=rows if rows is not None else _member_rows(),
        member_placements=_placements(), section_matcher=matcher or _matcher(),
        plate_joint_reader=None if reader is _UNSET else reader)


# ======================================================================================
# 1. The gate fires BEFORE geometry, and it fails closed.
# ======================================================================================
class TestTheGateFiresBeforeGeometry:
    def test_no_reader_fails_closed(self):
        result = _run()                                   # a reader was never supplied
        assert result.validation_passed is False
        assert result.reviewed_assembly is None            # NO geometry was produced
        failure = result.validation_failure
        assert failure is not None and failure.stage == PIPELINE_STAGE_PLATE_JOINT
        assert failure.error_code == PIPELINE_GAP_ERROR_CODE

    def test_a_missing_decision_blocks(self):
        result = _run(reader=_reader())
        assert result.validation_failure.stage == PIPELINE_STAGE_PLATE_JOINT
        assert result.validation_failure.error_code == PLATE_JOINT_REVIEW_REQUIRED
        assert result.reviewed_assembly is None

    @pytest.mark.parametrize("kind", ["UNRESOLVED", "REJECTED"])
    def test_an_unresolved_or_rejected_decision_blocks(self, kind):
        result = _run(reader=_reader(_row(decision_kind=kind, joint_face_statement=None,
                                          datum_statement=None)))
        assert result.validation_failure.error_code == PLATE_JOINT_REVIEW_REQUIRED

    def test_two_decisions_at_one_revision_block(self):
        result = _run(reader=_reader(_row(review_revision=1), _row(review_revision=1,
                                                                   decision_kind="UNRESOLVED")))
        assert result.validation_failure.error_code == PLATE_JOINT_REVIEW_REQUIRED

    def test_a_decision_recorded_after_the_baseline_still_governs(self):
        """THE AUTHORITATIVE CONVENTION: the workflow is reconstructed from a revision-0
        baseline, and a human records their decision against whatever revision the review was
        at. A decision at revision 7 must NOT be stale — the latest governs."""
        result = _run(reader=_reader(_row(review_revision=7)))
        failure = result.validation_failure
        assert failure is None or failure.stage != PIPELINE_STAGE_PLATE_JOINT

    def test_the_latest_decision_governs_whatever_revision_either_was_recorded_at(self):
        early = _run(reader=_reader(_row(review_revision=0), _row(review_revision=9)))
        assert early.validation_failure.stage != PIPELINE_STAGE_PLATE_JOINT
        # ...and a LATER refusal still refuses, at any revision
        refused = _run(reader=_reader(_row(review_revision=9),
                                      _row(review_revision=12, decision_kind="UNRESOLVED",
                                           joint_face_statement=None, datum_statement=None)))
        assert refused.validation_failure.error_code == PLATE_JOINT_REVIEW_REQUIRED

    def test_a_decision_for_another_carrier_blocks(self):
        result = _run(reader=_reader(_row(carrier_mark="009")))
        assert result.validation_failure.error_code == PLATE_JOINT_REVIEW_REQUIRED

    def test_an_unavailable_store_blocks_and_is_distinguishable(self):
        result = _run(reader=_reader(_row(), store_read=False))
        assert result.validation_failure.error_code == PLATE_JOINT_STORE_UNAVAILABLE
        assert result.validation_failure.error_code != PLATE_JOINT_REVIEW_REQUIRED

    def test_a_reader_that_returns_something_other_than_a_read_is_refused(self):
        result = _run(reader=lambda plate: ())
        assert result.validation_failure.stage == PIPELINE_STAGE_PLATE_JOINT
        assert result.validation_failure.error_code == PIPELINE_GAP_ERROR_CODE


# ======================================================================================
# 2. A resolved decision is a prerequisite — and it invents nothing.
# ======================================================================================
class TestAResolvedDecision:
    def test_a_resolved_decision_does_not_block_at_the_gate(self):
        result = _run(reader=_reader(_row()))
        failure = result.validation_failure
        assert failure is None or failure.stage != PIPELINE_STAGE_PLATE_JOINT

    def test_the_gate_supplies_no_face_placement_or_weld(self):
        """The gate's whole output is a CODE and a sentence. Nothing here is geometry."""
        result = _run(reader=_reader(_row()))
        failure = result.validation_failure
        # whether or not a later stage failed for the stub matcher, the JOINT gate contributed no
        # assembly, no face, no coordinate and no weld: a resolved decision placed nothing.
        assert result.reviewed_assembly is None
        assert "weld" not in (failure.message.lower() if failure else "")
        assert not hasattr(result, "face") and not hasattr(result, "attachment_surfaces")


# ======================================================================================
# 3. Scope is READ from the catalogue — and non-plate workflows are untouched.
# ======================================================================================
class TestTheScopeIsReadNotDeclared:
    """The scope of a plate joint is the CATALOGUE family of each member's own section and the
    connection's own member list — never a mark, a proximity or a caller's boolean."""

    def _rows(self, **sections):
        return {mark: {"mark": mark, "section_name": section} for mark, section in sections.items()}

    def test_the_real_connection_is_scoped_by_the_catalogue_family(self):
        assert plate_marks_in_connection(
            self._rows(**{CAR: "310UB40", PLATE: "180X20FL"}), _matcher()) == (PLATE,)

    def test_a_non_plate_connection_is_out_of_scope(self):
        assert plate_marks_in_connection(self._rows(A="310UB40", B="250PFC"), _matcher()) == ()

    def test_a_connection_of_plates_alone_has_no_carrier(self):
        assert plate_marks_in_connection(
            self._rows(A="180X20FL", B="180X20FL"), _matcher()) == ()

    def test_a_mark_prefix_does_not_make_a_member_a_plate(self):
        """A member MARKED 'PL-X' whose section is a UB is a carrier, not a plate."""
        assert plate_marks_in_connection(
            self._rows(**{"PL-X": "310UB40", PLATE: "180X20FL"}), _matcher()) == (PLATE,)

    def test_an_unknown_family_is_not_treated_as_a_plate(self):
        assert plate_marks_in_connection(
            self._rows(A="UNKNOWN-TOKEN", B="310UB40"), _matcher()) == ()

    def test_a_non_plate_connection_proceeds_past_the_gate(self):
        """A connection whose members are not plates is untouched by the gate, exactly as it was
        before the gate existed — no reader is consulted and no joint is required."""
        result = _run(matcher=_matcher(plate_family="UB"))
        failure = result.validation_failure
        assert failure is None or failure.stage != PIPELINE_STAGE_PLATE_JOINT


# ======================================================================================
# 4. Dispatch cannot bypass the gate.
# ======================================================================================
class TestTheProductionReaderBinding:
    """The binding is `project_workflow_reconstruction._plate_joint_reader_from_store`. The
    PROJECT ID IS BOUND THERE, so a gate is only ever handed decisions recorded for its own
    project — never another project's, however the marks compare."""

    def _reader_for(self, read, project_id="PROJ-A"):
        return _plate_joint_reader_from_store(
            types.SimpleNamespace(read_plate_joint_decisions=read), project_id)

    def test_the_reader_binds_the_project_it_was_built_for(self):
        asked = []

        def read(project_id, *, plate_mark=None):
            asked.append((project_id, plate_mark))
            return JointDecisionRead(decisions=(), store_read=True)

        self._reader_for(read)("PL008")
        assert asked == [("PROJ-A", "PL008")]

    def test_a_read_that_fails_is_unavailable_never_empty_and_never_a_crash(self):
        def read(project_id, *, plate_mark=None):
            raise RuntimeError("the store is unreachable")

        got = self._reader_for(read)("PL008")
        assert got.store_read is False and got.decisions == ()

    def test_a_store_that_cannot_state_decisions_yields_no_reader(self):
        """No read on the store -> no reader at all, so the pipeline fails CLOSED rather than
        being handed an invented empty history."""
        assert _plate_joint_reader_from_store(types.SimpleNamespace(), "PROJ-A") is None

    def test_a_decision_for_another_project_cannot_satisfy_this_project(self):
        """Even if a reader handed the gate another project's row, the PROJECT match refuses it."""
        foreign = dict(_row(), project_id="PROJ-B")
        result = _run(reader=_reader(foreign))
        assert result.validation_failure.stage == PIPELINE_STAGE_PLATE_JOINT
        assert result.validation_failure.error_code == PLATE_JOINT_REVIEW_REQUIRED


class TestDispatchCannotBypass:
    def test_a_failed_gate_is_not_an_accepted_permission_so_nothing_is_dispatched(self, tmp_path):
        result = _run(reader=_reader())                    # no decision -> the gate refuses
        assert result.automation_gate_result.decision != AUTOMATION_DECISION_AUTO
        gate = evaluate_fabrication_output_gate(result)    # the genuine 7AE permission
        drawn = []
        dispatched = dispatch_fabrication_drawing(
            gate, result, tmp_path,
            drawing_entry=lambda *args, **kwargs: drawn.append(args))
        assert drawn == []                                 # no drawing entry was ever called
        assert dispatched.output_status != OUTPUT_STATUS_GENERATED
