"""J63J2 — THE PLATE-JOINT READINESS GATE: what blocks an assembly, and what does not.

WHAT THIS PROVES
================
A plate cannot reach an assembly until its JOINT is decided — and a decided joint is still not a
licence: a resolved decision creates no placement, selects no face, supplies no coordinate and
generates no weld, so the frame and the placements block exactly as they did before.

THE DISTINCTION THIS FILE EXISTS FOR
====================================
A decision store that could NOT BE READ is not a store with no decisions. The first is unknown —
an unapplied migration or a failed read — and is reported as `PLATE_JOINT_STORE_UNAVAILABLE`; the
second is decided-nothing and is reported as `PLATE_JOINT_REVIEW_REQUIRED`. Collapsing them would
turn an unknown into a decided-nothing, which is the failure mode this gate is for.

OFFLINE: mappings in, codes out. No database, no model, no CAD.
"""
from __future__ import annotations

import ast
import inspect
import os

os.environ.setdefault("SUPABASE_URL", "https://plate-joint-readiness.test.supabase.co")
os.environ.setdefault("SUPABASE_SERVICE_ROLE_KEY", "plate-joint-readiness-placeholder")

import pytest  # noqa: E402

from app.cad_engine import plate_joint_readiness as readiness  # noqa: E402
from app.cad_engine.plate_joint_readiness import (  # noqa: E402
    PLATE_JOINT_REVIEW_REQUIRED,
    PLATE_JOINT_STORE_UNAVAILABLE,
    STORE_READ,
    STORE_UNAVAILABLE,
    assembly_blockers,
    joint_readiness,
)
from app.engineering_data.section_catalogue import CatalogueMatcher  # noqa: E402
from app.validation.member_readiness import (  # noqa: E402
    REMEDY_PLACEMENT_OR_CONNECTION_REVIEW_REQUIRED,
    preflight_member,
    preflight_members,
)

PROJECT = "PROJ-SELBY"
PLATE = "PL008"
CARRIER = "008"
FACE = "welded across the beam's end, fillet all round"
DATUM = "measured from the beam's near end"


def _row(**overrides) -> dict:
    """A recorded decision row that HOLDS TOGETHER — the record's own rules accept it."""
    row = {
        "project_id": PROJECT, "plate_mark": PLATE, "carrier_mark": CARRIER,
        "decision_kind": "RESOLVED_HUMAN", "rationale": "read off sheet 008 VIEW A-A",
        "joint_face_statement": FACE, "datum_statement": DATUM, "datum_offset_mm": None,
        "evidence_document_id": None, "evidence_page": None, "review_revision": 0,
    }
    row.update(overrides)
    return row


def _read(rows, *, carrier=CARRIER, store_read=True, project=PROJECT, carriers=None):
    return joint_readiness(
        PLATE, rows, store_read=store_read, project_id=project,
        carrier_marks=(carrier,) if carriers is None and carrier is not None else carriers)


# ======================================================================================
# 1. What blocks: no decision, unresolved, rejected.
# ======================================================================================
class TestTheBlockingStates:
    def test_no_decision_blocks(self):
        result = _read([])
        assert result.blockers == (PLATE_JOINT_REVIEW_REQUIRED,)
        assert result.decided is False and result.decision_kind is None

    @pytest.mark.parametrize("kind", ["UNRESOLVED", "REJECTED"])
    def test_an_unresolved_or_rejected_decision_blocks(self, kind):
        result = _read([_row(decision_kind=kind, joint_face_statement=None, datum_statement=None)])
        assert result.blockers == (PLATE_JOINT_REVIEW_REQUIRED,)
        assert result.decision_kind == kind and result.decided is False

    def test_a_row_that_no_longer_holds_together_blocks(self):
        # a RESOLVED_HUMAN row with no stated joint is a row the record itself would refuse
        result = _read([_row(joint_face_statement=None)])
        assert result.blockers == (PLATE_JOINT_REVIEW_REQUIRED,)

    def test_two_decisions_at_one_revision_block(self):
        result = _read([_row(review_revision=2), _row(review_revision=2, decision_kind="UNRESOLVED")])
        assert result.blockers == (PLATE_JOINT_REVIEW_REQUIRED,)

    def test_a_decision_naming_another_carrier_blocks(self):
        result = _read([_row(carrier_mark="009")])
        assert result.blockers == (PLATE_JOINT_REVIEW_REQUIRED,)

    def test_a_decision_for_another_project_blocks(self):
        result = _read([_row(project_id="SOME-OTHER-PROJECT")])
        assert result.blockers == (PLATE_JOINT_REVIEW_REQUIRED,)
        assert "not this one" in result.note

    def test_a_decision_for_another_plate_blocks(self):
        """A decision for PL009 does not govern PL008 merely because PL009 is a project member."""
        result = _read([_row(plate_mark="PL009")])
        assert result.blockers == (PLATE_JOINT_REVIEW_REQUIRED,)
        assert "not 'PL008'" in result.note

    def test_several_carrier_candidates_require_the_decision_to_name_one(self):
        """A two-carrier connection (008 + CL004) blocks unless the decision names one of them —
        and PASSES when it does, because the reviewer has identified which."""
        both = ("008", "CL004")
        unnamed = _read([_row(carrier_mark="999")], carriers=both)
        assert unnamed.blockers == (PLATE_JOINT_REVIEW_REQUIRED,)
        assert "does not choose" in unnamed.note
        named = _read([_row(carrier_mark="CL004")], carriers=both)
        assert named.blockers == () and named.decided is True

    def test_a_decision_for_its_own_plate_and_carrier_permits_the_gate_to_pass(self):
        result = _read([_row()])
        assert result.blockers == () and result.decided is True
        # ...and it still authorises no geometry: the frame and placements are separate blockers
        assert assembly_blockers(result, frame_declared=False, placements_supplied=False) == \
            (REMEDY_PLACEMENT_OR_CONNECTION_REVIEW_REQUIRED,)


# ======================================================================================
# 2. What a resolved decision does — and does NOT — do.
# ======================================================================================
class TestAResolvedDecision:
    def test_a_resolved_decision_adds_no_joint_blocker(self):
        result = _read([_row(review_revision=0), _row(review_revision=1,
                                                      decision_kind="RESOLVED_DOCUMENT",
                                                      evidence_document_id="doc-a",
                                                      evidence_page=8)])
        assert result.blockers == () and result.decided is True
        assert result.decision_kind == "RESOLVED_DOCUMENT"      # the LATEST revision governs

    def test_two_rows_at_different_revisions_are_not_contradictory(self):
        assert _read([_row(review_revision=0), _row(review_revision=1)]).blockers == ()

    def test_a_resolved_decision_still_needs_a_frame_and_placements(self):
        joint = _read([_row()])
        assert joint.decided is True
        blockers = assembly_blockers(joint, frame_declared=False, placements_supplied=True)
        assert blockers == (REMEDY_PLACEMENT_OR_CONNECTION_REVIEW_REQUIRED,)
        assert assembly_blockers(joint, frame_declared=True, placements_supplied=False) == \
            (REMEDY_PLACEMENT_OR_CONNECTION_REVIEW_REQUIRED,)

    def test_an_assembly_is_unblocked_only_when_everything_is_supplied(self):
        assert assembly_blockers(_read([_row()]), frame_declared=True, placements_supplied=True) == ()

    def test_a_resolved_decision_creates_no_placement_coordinate_or_face(self):
        """The gate returns CODES. It has no field for a coordinate, a transform or a face."""
        import dataclasses

        names = {field.name for field in dataclasses.fields(readiness.JointReadiness)}
        assert names == {"plate_mark", "carrier_mark", "decision_kind", "store_state", "blockers",
                         "note"}
        assert {"x", "y", "z", "coordinates", "placement", "surface_reference", "face"} & names \
            == set()

    def test_the_module_imports_no_cad_library(self):
        modules = set()
        for node in ast.walk(ast.parse(inspect.getsource(readiness))):
            if isinstance(node, ast.Import):
                modules.update(alias.name for alias in node.names)
            elif isinstance(node, ast.ImportFrom) and node.module:
                modules.add(node.module)
        assert not any("cadquery" in module.lower() for module in modules), modules


# ======================================================================================
# 2b. The revision LIFECYCLE — a later decision governs, and a later refusal still refuses.
#
# A decision is never edited: a change is a NEW row at a later revision (the table's unique key
# refuses a second row at one revision). So the governing decision is the one at the HIGHEST
# revision, whatever kind it is — a later UNRESOLVED SUPERSEDES an earlier RESOLVED, which is the
# whole point of recording a refusal.
# ======================================================================================
class TestTheRevisionLifecycle:
    def _resolved(self, revision):
        return _row(review_revision=revision)

    def _unresolved(self, revision, kind="UNRESOLVED"):
        return _row(review_revision=revision, decision_kind=kind, joint_face_statement=None,
                    datum_statement=None)

    def test_the_baseline_revision_is_not_required_of_the_governing_decision(self):
        """THE AUTHORITATIVE CONVENTION. A workflow is reconstructed from a revision-0 baseline,
        but a human records a decision against the revision the review was AT — so the LATEST
        decision governs whatever revision that is, and a later one is never stale."""
        assert _read([self._resolved(7)]).blockers == ()
        assert _read([self._resolved(0), self._resolved(7)]).blockers == ()
        assert _read([self._resolved(41)]).decided is True

    def test_a_later_unresolved_supersedes_an_earlier_resolved(self):
        result = _read([self._resolved(0), self._unresolved(1)])
        assert result.blockers == (PLATE_JOINT_REVIEW_REQUIRED,)
        assert result.decision_kind == "UNRESOLVED"

    def test_a_later_rejected_supersedes_an_earlier_resolved(self):
        result = _read([self._resolved(0), self._unresolved(1, kind="REJECTED")])
        assert result.blockers == (PLATE_JOINT_REVIEW_REQUIRED,)
        assert result.decision_kind == "REJECTED"

    def test_a_later_resolved_supersedes_an_earlier_unresolved(self):
        result = _read([self._unresolved(0), self._resolved(3)])
        assert result.blockers == () and result.decided is True
        assert result.decision_kind == "RESOLVED_HUMAN"

    def test_revision_ties_block_rather_than_ordering_the_rows(self):
        """The table refuses a second row at one revision; a set carrying two is a state this
        gate refuses to order, and it blocks rather than picking one."""
        assert _read([self._resolved(2), self._unresolved(2)]).blockers == \
            (PLATE_JOINT_REVIEW_REQUIRED,)

    def test_the_governing_decision_is_the_highest_revision_not_the_last_row(self):
        """Order in the sequence is not revision order: the highest revision governs either way."""
        forward = _read([self._resolved(1), self._unresolved(4)])
        backward = _read([self._unresolved(4), self._resolved(1)])
        assert forward.blockers == backward.blockers == (PLATE_JOINT_REVIEW_REQUIRED,)


# ======================================================================================
# 3. The store's ABSENCE is not the store's EMPTINESS.
# ======================================================================================
class TestTheStoreStates:
    def test_an_unavailable_store_is_reported_as_unavailable_never_as_empty(self):
        result = _read([], store_read=False)
        assert result.blockers == (PLATE_JOINT_STORE_UNAVAILABLE,)
        assert result.store_state == STORE_UNAVAILABLE

    def test_an_empty_history_is_reported_as_a_decision_that_is_missing(self):
        result = _read([])
        assert result.blockers == (PLATE_JOINT_REVIEW_REQUIRED,)
        assert result.store_state == STORE_READ

    def test_the_two_states_are_distinguishable_by_both_code_and_state(self):
        empty = _read([])
        unavailable = _read([], store_read=False)
        assert unavailable.blockers != empty.blockers
        assert unavailable.store_state != empty.store_state
        assert unavailable.decided is False and empty.decided is False

    def test_an_unavailable_store_blocks_even_though_rows_were_offered(self):
        """A read that failed cannot be rescued by rows that happened to be in hand."""
        result = joint_readiness(PLATE, [_row()], store_read=False, carrier_marks=(CARRIER,))
        assert result.blockers == (PLATE_JOINT_STORE_UNAVAILABLE,)


# ======================================================================================
# 4. Composition — other authorities' blockers are carried through unchanged.
# ======================================================================================
class TestComposition:
    def test_other_blockers_are_carried_through_unchanged(self):
        joint = _read([])
        blockers = assembly_blockers(joint, other_blockers=("NAMING_REVIEW_REQUIRED",),
                                     frame_declared=True, placements_supplied=True)
        assert blockers == (PLATE_JOINT_REVIEW_REQUIRED, "NAMING_REVIEW_REQUIRED")

    def test_the_result_is_stable_and_de_duplicated(self):
        joint = _read([])
        blockers = assembly_blockers(joint, other_blockers=(PLATE_JOINT_REVIEW_REQUIRED,),
                                     frame_declared=False, placements_supplied=False)
        assert blockers == (PLATE_JOINT_REVIEW_REQUIRED,
                            REMEDY_PLACEMENT_OR_CONNECTION_REVIEW_REQUIRED)
        assert assembly_blockers(joint, frame_declared=False, placements_supplied=False) == blockers


# ======================================================================================
# 5. It is the EXISTING preflight, extended — not a second readiness system.
# ======================================================================================
class TestTheExistingPreflightCarriesIt:
    def _member(self, mark=PLATE, section="180X20FL", length=340.0):
        return {"mark": mark, "section": section, "length_mm": length, "member_type": "plate"}

    def test_a_plate_with_an_undecided_joint_carries_the_joint_blocker(self):
        finding = preflight_member(self._member(), CatalogueMatcher(),
                                   joint_readiness=_read([]))
        assert PLATE_JOINT_REVIEW_REQUIRED in finding.drawing_blockers

    def test_an_unavailable_store_carries_its_own_blocker(self):
        finding = preflight_member(self._member(), CatalogueMatcher(),
                                   joint_readiness=_read([], store_read=False))
        assert PLATE_JOINT_STORE_UNAVAILABLE in finding.drawing_blockers
        assert PLATE_JOINT_REVIEW_REQUIRED not in finding.drawing_blockers

    def test_a_resolved_joint_does_not_clear_the_placement_blocker(self):
        """The preflight still reports the placement blocker — a decided joint is not a placement."""
        finding = preflight_member(self._member(), CatalogueMatcher(),
                                   joint_readiness=_read([_row()]))
        assert REMEDY_PLACEMENT_OR_CONNECTION_REVIEW_REQUIRED in finding.drawing_blockers
        assert PLATE_JOINT_REVIEW_REQUIRED not in finding.drawing_blockers

    def test_section_identity_still_takes_the_latest_revision_per_mark(self):
        from app.production_review.project_workflow_reconstruction import _apply_section_identities

        class _Store:
            def member_section_decisions_for_project(self, project_id):
                return [
                    {"member_mark": "PL008", "drawing_token": "180x20FL",
                     "decision_kind": "RESOLVED_HUMAN", "rationale": "r", "review_revision": 0,
                     "reviewer": "r", "resolved_section_name": "180X20FL"},
                    {"member_mark": "PL008", "drawing_token": "180x20FL",
                     "decision_kind": "UNRESOLVED", "rationale": "r", "review_revision": 4,
                     "reviewer": "r"},
                ]

        out = _apply_section_identities(_Store(), "P", {"PL008": {"mark": "PL008",
                                                                "section_name": "180x20fl"}})
        assert out["PL008"]["section_name"] == "180x20fl"     # the later UNRESOLVED supersedes

    def test_placement_still_takes_the_latest_revision_per_mark(self):
        from app.cad_engine.member_positions import (
            MemberPositionDecision,
            project_member_positions,
        )

        supplied = MemberPositionDecision(
            member_mark="PL008", decision_state="SUPPLIED", rationale="r", review_revision=0,
            reviewer="r", x_mm=0.0, y_mm=0.0, z_mm=0.0, rotation_x_deg=0.0, rotation_y_deg=0.0,
            rotation_z_deg=0.0, frame_id="F")
        later_unresolved = MemberPositionDecision(
            member_mark="PL008", decision_state="UNRESOLVED", rationale="r", review_revision=5,
            reviewer="r")

        placements, applied = project_member_positions(
            ["PL008"], [supplied, later_unresolved], current_frame_id="F")
        assert placements == {} and applied == ()          # the later UNRESOLVED supersedes
        alone, _ = project_member_positions(["PL008"], [supplied], current_frame_id="F")
        assert "PL008" in alone

    def test_a_member_with_no_joint_preflight_is_unchanged(self):
        """Callers that say nothing about a joint keep exactly the behaviour they had."""
        without = preflight_member(self._member(mark="005", section="250X90PFC", length=2613.0),
                                   CatalogueMatcher())
        assert without.drawing_blockers == (REMEDY_PLACEMENT_OR_CONNECTION_REVIEW_REQUIRED,)


# ======================================================================================
# 6. The ENFORCEMENT SEAM — an unchecked joint is not a decided one.
#
# The audit found the gate is enforced by NO assembly-producing path: every caller omits
# `joint_readiness`, and the omission was silently read as "no joint blocker". A caller that
# says a plate joint is IN SCOPE must now preflight it, or it blocks. This is opt-in, so no
# existing caller changes — which is exactly why the finding is reported rather than papered
# over: today, no production path opts in.
# ======================================================================================
class TestTheEnforcementSeam:
    def _member(self):
        return {"mark": PLATE, "section": "180X20FL", "length_mm": 340.0, "member_type": "plate"}

    def test_declaring_a_joint_in_scope_without_preflighting_it_blocks(self):
        """`joint_readiness=None` is NOT permission: an unchecked joint blocks."""
        finding = preflight_member(self._member(), CatalogueMatcher(), plate_joint_required=True)
        assert PLATE_JOINT_REVIEW_REQUIRED in finding.drawing_blockers

    def test_declaring_a_joint_in_scope_with_a_resolved_joint_does_not_block_on_the_joint(self):
        finding = preflight_member(self._member(), CatalogueMatcher(), plate_joint_required=True,
                                   joint_readiness=_read([_row()]))
        assert PLATE_JOINT_REVIEW_REQUIRED not in finding.drawing_blockers
        # ...but the placement prerequisite is untouched
        assert REMEDY_PLACEMENT_OR_CONNECTION_REVIEW_REQUIRED in finding.drawing_blockers

    def test_declaring_a_joint_in_scope_with_an_undecided_joint_still_blocks(self):
        finding = preflight_member(self._member(), CatalogueMatcher(), plate_joint_required=True,
                                   joint_readiness=_read([]))
        assert PLATE_JOINT_REVIEW_REQUIRED in finding.drawing_blockers

    def test_the_requirement_is_opt_in_so_existing_callers_are_unchanged(self):
        """The default keeps the EXACT blockers a caller had before this seam existed."""
        default = preflight_member(self._member(), CatalogueMatcher())
        assert default.drawing_blockers == (REMEDY_PLACEMENT_OR_CONNECTION_REVIEW_REQUIRED,)

    def test_the_single_member_and_sequence_preflights_agree(self):
        finding = preflight_member(self._member(), CatalogueMatcher(), plate_joint_required=True)
        findings = preflight_members([self._member()], CatalogueMatcher(), plate_joint_required=True)
        assert findings[0].drawing_blockers == finding.drawing_blockers
