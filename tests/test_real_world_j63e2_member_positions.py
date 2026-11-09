"""J63E2 — HUMAN-RECORDED MEMBER PLACEMENT, offline.

Five bands:

  A. the PURE record and projection (no I/O) — units, the declared frame, the finite bounds,
     and the rule that an UNRESOLVED decision supplies no coordinates;
  B. the COMPOSITION — every refusal this route can state, over injected seams;
  C. the RECONSTRUCTION — a SUPPLIED decision becomes a genuine `MemberPlacement` in memory,
     and a member with no decision stays ABSENT (absence is never a fabricated origin);
  D. the SURFACES and the GUARDS — the route is registered POST-only behind the existing
     credential, the read-only page shows provenance and unresolved state, and 7Q still
     refuses a nonzero rotation that the RECORD happily accepted;
  E. the MIGRATION — additive, and authored but not applied.

Everything is offline: the database (claim, decision store, project store) is doubled, and no
CAD is built.
"""
from __future__ import annotations

import ast
import os
import types
from pathlib import Path

os.environ.setdefault("SUPABASE_URL", "https://j63e2-positions.test.supabase.co")
os.environ.setdefault("SUPABASE_SERVICE_ROLE_KEY", "j63e2-placeholder-not-a-credential")

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

import app.cad_engine.member_positions as positions  # noqa: E402
import app.production_member_positions as route  # noqa: E402
from app.engineering_data.member_position_decision_repository import (  # noqa: E402
    MemberPositionRefused,
)

REPO = Path(__file__).resolve().parent.parent
PURE_MODULE = REPO / "app" / "cad_engine" / "member_positions.py"
ROUTE_MODULE = REPO / "app" / "production_member_positions.py"
MAIN_PATH = REPO / "app" / "main.py"
MIGRATION_PATH = REPO / "supabase" / "migrations" / "20261009010000_j63e2_member_positions.sql"

PROJECT_ID = "PROJ-J63E2"
FRAME_ID = "frame-0000-0000-0000-000000000001"
FRAME_ROW = {
    "id": FRAME_ID, "project_id": PROJECT_ID, "frame_revision": 1,
    "name": "Selby Square project frame", "origin_description": "grid A/1, ground floor, RL 0.000",
    "x_axis_description": "+X grid A", "y_axis_description": "+Y grid 1",
    "z_axis_description": "+Z up", "units": "mm", "rotation_units": "degrees",
    "handedness": "RIGHT_HANDED", "rationale": "set out from the structural GA",
    "declared_by": "reviewer-1", "current": True, "evidence_document_id": "doc-a",
    "evidence_page": 1, "declared_at": "T",
}


# ======================================================================================
# Doubles.
# ======================================================================================
class _Store:
    def __init__(self, *, marks=("005", "PL018"), document_ids=("doc-a",), frame=True):
        self._marks = tuple(marks)
        self._documents = tuple(document_ids)
        self._frame = FRAME_ROW if frame else None

    def member_rows_for_project(self, project_id):
        return [{"mark": mark} for mark in self._marks]

    def project_documents_for_project(self, project_id):
        return [{"id": document} for document in self._documents]

    def current_project_coordinate_frame(self, project_id):
        return None if self._frame is None else dict(self._frame)


class _ClaimRefused(Exception):
    def __init__(self, code):
        super().__init__(code)
        self.code = code


class _Claims:
    def __init__(self, *, refuse=None):
        self.refuse = refuse
        self.released = []

    def acquire_project_review_claim(self, project_id, holder, *, client=None):
        if self.refuse:
            raise _ClaimRefused(self.refuse)
        return types.SimpleNamespace(claim_token="tok-1")

    def release_project_review_claim(self, project_id, claim_token, *, client=None):
        self.released.append(claim_token)


class _Decisions:
    def __init__(self, *, refuse=None):
        self.refuse = refuse
        self.calls = []

    def __call__(self, project_id, **kwargs):
        if self.refuse:
            raise MemberPositionRefused(self.refuse, "the database said no")
        self.calls.append((project_id, kwargs))
        return {
            "member_mark": kwargs["member_mark"],
            "decision_state": kwargs["decision_state"],
            "frame_id": kwargs.get("frame_id"),
            "reviewer": kwargs["reviewer"],
            "review_revision": kwargs["review_revision"],
            "recorded_at": "2026-10-11T00:00:00Z",
        }


def _supplied_body(**overrides):
    body = {
        "expected_revision": 0, "member_mark": "005", "decision_state": "SUPPLIED",
        "rationale": "measured on site against the set-out frame",
        "frame_id": FRAME_ID, "x_mm": 1000.0, "y_mm": 0.0, "z_mm": 2400.0,
        "rotation_x_deg": 0.0, "rotation_y_deg": 0.0, "rotation_z_deg": 0.0,
    }
    body.update(overrides)
    return body


class _Frames:
    """The frame store the placement route reads the frame in force from."""

    def __init__(self, *, current=FRAME_ROW):
        self._current = current

    def current_frame_rows_for_project(self, project_id, **kwargs):
        return [] if self._current is None else [dict(self._current)]


def _record(body, *, store=None, claims=None, decisions=None, frames=None, head=0):
    return route.record_member_position(
        PROJECT_ID, reviewer="reviewer-1", body=body,
        store=store or _Store(), claims=claims or _Claims(),
        decisions=decisions or _Decisions(), frames=frames or _Frames(),
        head_revision=head, client=object(),
    )


def _decision(mark="005", state="SUPPLIED", revision=0, **kwargs):
    base = dict(
        member_mark=mark, decision_state=state, rationale="why", review_revision=revision,
        reviewer="reviewer-1",
    )
    base.update(kwargs)
    return positions.MemberPositionDecision(**base)


# ======================================================================================
# A. THE PURE RECORD.
# ======================================================================================
class TestThePureRecord:
    def test_the_two_states_and_the_units_are_declared(self):
        assert positions.DECISION_STATES == ("SUPPLIED", "UNRESOLVED")
        assert positions.UNITS_TRANSLATION == "mm"
        assert positions.UNITS_ROTATION == "degrees"
        assert positions.DECISION_PROVENANCE["SUPPLIED"] == "HUMAN_SUPPLEMENTED"
        assert positions.DECISION_PROVENANCE["UNRESOLVED"] is None

    def test_a_supplied_placement_yields_the_member_placement_keywords(self):
        kwargs = positions.placement_kwargs(_decision(
            x_mm=1.0, y_mm=2.0, z_mm=3.0,
            rotation_x_deg=0.0, rotation_y_deg=0.0, rotation_z_deg=90.0,
            frame_id=FRAME_ID))
        assert kwargs == {"x": 1.0, "y": 2.0, "z": 3.0,
                          "rotation_x": 0.0, "rotation_y": 0.0, "rotation_z": 90.0}

    def test_an_unresolved_placement_yields_nothing(self):
        assert positions.placement_kwargs(_decision(state="UNRESOLVED")) is None

    def test_a_supplied_placement_with_no_frame_reference_is_refused(self):
        """J63E6 — no free-text frame qualifies: a placement with no frame id is not recordable."""
        assert not hasattr(positions, "validate_frame")          # the free-text rule is gone
        assert "FRAME_NON_DECLARATIONS" not in dir(positions)
        with pytest.raises(ValueError):
            positions.validate_position_values(
                decision_state="SUPPLIED", x_mm=0.0, y_mm=0.0, z_mm=0.0,
                rotation_x_deg=0.0, rotation_y_deg=0.0, rotation_z_deg=0.0, frame_id=None,
                rationale="why", evidence_document_id=None, evidence_page=None, member_mark="005")

    @pytest.mark.parametrize("value", [float("nan"), float("inf"), float("-inf")])
    def test_non_finite_values_are_refused(self, value):
        with pytest.raises(ValueError):
            positions.validate_position_values(
                decision_state="SUPPLIED", x_mm=value, y_mm=0.0, z_mm=0.0,
                rotation_x_deg=0.0, rotation_y_deg=0.0, rotation_z_deg=0.0,
                frame_id=FRAME_ID,
                rationale="why", evidence_document_id=None, evidence_page=None,
                member_mark="005")

    @pytest.mark.parametrize("value", ["100", None, True, [1]])
    def test_malformed_values_are_refused(self, value):
        with pytest.raises(ValueError):
            positions.validate_position_values(
                decision_state="SUPPLIED", x_mm=value, y_mm=0.0, z_mm=0.0,
                rotation_x_deg=0.0, rotation_y_deg=0.0, rotation_z_deg=0.0,
                frame_id=FRAME_ID,
                rationale="why", evidence_document_id=None, evidence_page=None,
                member_mark="005")

    def test_out_of_range_values_are_refused(self):
        with pytest.raises(ValueError):
            positions.validate_position_values(
                decision_state="SUPPLIED", x_mm=positions.MAX_TRANSLATION_MM * 2, y_mm=0.0,
                z_mm=0.0, rotation_x_deg=0.0, rotation_y_deg=0.0, rotation_z_deg=0.0,
                frame_id=FRAME_ID, rationale="why", evidence_document_id=None, evidence_page=None,
                member_mark="005")
        with pytest.raises(ValueError):
            positions.validate_position_values(
                decision_state="SUPPLIED", x_mm=0.0, y_mm=0.0, z_mm=0.0,
                rotation_x_deg=0.0, rotation_y_deg=0.0, rotation_z_deg=720.0, frame_id=FRAME_ID,
                rationale="why", evidence_document_id=None, evidence_page=None,
                member_mark="005")

    def test_a_supplied_placement_must_supply_every_value(self):
        with pytest.raises(ValueError):
            positions.validate_position_values(
                decision_state="SUPPLIED", x_mm=None, y_mm=0.0, z_mm=0.0,
                rotation_x_deg=0.0, rotation_y_deg=0.0, rotation_z_deg=0.0,
                frame_id=FRAME_ID,
                rationale="why", evidence_document_id=None, evidence_page=None,
                member_mark="005")

    def test_an_unresolved_decision_may_supply_no_coordinates(self):
        with pytest.raises(ValueError):
            positions.validate_position_values(
                decision_state="UNRESOLVED", x_mm=1.0, y_mm=None, z_mm=None,
                rotation_x_deg=None, rotation_y_deg=None, rotation_z_deg=None, frame_id=None,
                rationale="why", evidence_document_id=None, evidence_page=None,
                member_mark="005")
        # and the honest case passes
        positions.validate_position_values(
            decision_state="UNRESOLVED", x_mm=None, y_mm=None, z_mm=None,
            rotation_x_deg=None, rotation_y_deg=None, rotation_z_deg=None, frame_id=None,
            rationale="why", evidence_document_id=None, evidence_page=None, member_mark="005")


# ======================================================================================
# B. THE COMPOSITION.
# ======================================================================================
class TestRecordingAValidPlacement:
    def test_a_valid_placement_is_recorded_with_the_declared_frame(self):
        decisions = _Decisions()
        outcome = _record(_supplied_body(), decisions=decisions)
        assert outcome["decision_state"] == "SUPPLIED"
        assert outcome["frame_id"] == FRAME_ID
        assert outcome["reviewer"] == "reviewer-1"
        project_id, kwargs = decisions.calls[0]
        assert project_id == PROJECT_ID
        assert kwargs["x_mm"] == 1000.0 and kwargs["review_revision"] == 0

    def test_the_claim_is_released(self):
        claims = _Claims()
        _record(_supplied_body(), claims=claims)
        assert claims.released == ["tok-1"]

    def test_the_claim_is_released_even_when_the_write_is_refused(self):
        claims = _Claims()
        with pytest.raises(route.MemberPositionRouteRefused):
            _record(_supplied_body(member_mark="PL999"), claims=claims)
        assert claims.released == ["tok-1"]

    def test_an_unresolved_decision_is_recorded_with_no_coordinates(self):
        outcome = _record({
            "expected_revision": 0, "member_mark": "005", "decision_state": "UNRESOLVED",
            "rationale": "no set-out information exists for this member",
        })
        assert outcome["decision_state"] == "UNRESOLVED"
        assert outcome["frame_id"] is None

    def test_a_recorded_placement_may_carry_a_nonzero_rotation(self):
        """The record accepts a human's statement; 7Q is what refuses it (see band D)."""
        outcome = _record(_supplied_body(rotation_x_deg=45.0))
        assert outcome["decision_state"] == "SUPPLIED"


class TestTheRefusals:
    def _refusal(self, body, **kwargs):
        with pytest.raises(route.MemberPositionRouteRefused) as caught:
            _record(body, **kwargs)
        return caught.value.code

    def test_a_supplied_placement_with_no_frame_reference_is_refused(self):
        assert self._refusal(_supplied_body(frame_id=None)) == route.INPUT_REFUSED_INVALID_FIELD

    def test_a_placement_naming_a_frame_that_is_not_in_force_is_refused(self):
        assert self._refusal(_supplied_body(frame_id="some-other-frame")) == route.FRAME_MISMATCH

    def test_a_placement_is_refused_when_the_project_has_no_frame_in_force(self):
        assert self._refusal(_supplied_body(), frames=_Frames(current=None)) == \
            route.FRAME_NOT_DECLARED

    def test_a_non_finite_value_is_refused_before_any_write(self):
        decisions = _Decisions()
        assert self._refusal(_supplied_body(x_mm=float("inf")), decisions=decisions) == \
            route.INPUT_REFUSED_INVALID_FIELD
        assert decisions.calls == []

    def test_an_unknown_member_is_refused(self):
        assert self._refusal(_supplied_body(member_mark="PL999")) == route.REFUSED_MEMBER_UNKNOWN

    def test_a_document_of_another_project_is_refused(self):
        assert self._refusal(_supplied_body(
            evidence_document_id="doc-elsewhere", evidence_page=5),
            store=_Store(document_ids=("doc-a",))) == route.REFUSED_DOCUMENT_NOT_OWNED

    def test_a_page_without_a_document_is_refused(self):
        assert self._refusal(_supplied_body(evidence_page=5)) == \
            route.INPUT_REFUSED_INVALID_FIELD

    def test_a_stale_or_ahead_revision_is_refused(self):
        assert self._refusal(_supplied_body(expected_revision=0), head=3) == \
            route.REFUSED_STALE_REVISION
        assert self._refusal(_supplied_body(expected_revision=5), head=3) == \
            route.REFUSED_STALE_REVISION

    def test_a_duplicate_decision_at_the_same_revision_is_refused(self):
        assert self._refusal(_supplied_body(),
                             decisions=_Decisions(refuse="MEMBER_POSITION_REFUSED_DUPLICATE")) == \
            route.REFUSED_DUPLICATE

    def test_a_claim_held_by_another_reviewer_is_refused(self):
        assert self._refusal(_supplied_body(),
                             claims=_Claims(refuse="CLAIM_REFUSED_ACTIVE")) == route.REFUSED_CLAIM

    def test_the_databases_own_refusal_of_an_invalidated_frame_is_carried(self):
        """J63E8: the BEFORE INSERT guard refuses a frame that is no longer current, and the
        route states it as a frame mismatch rather than as a success."""
        decisions = _Decisions(refuse="MEMBER_POSITION_REFUSED_FRAME_NOT_CURRENT")
        assert self._refusal(_supplied_body(), decisions=decisions) == route.FRAME_MISMATCH

    def test_the_databases_own_refusal_of_another_projects_frame_is_carried(self):
        decisions = _Decisions(refuse="MEMBER_POSITION_REFUSED_FRAME_NOT_IN_PROJECT")
        assert self._refusal(_supplied_body(), decisions=decisions) == route.FRAME_NOT_OWNED

    def test_server_owned_fields_are_refused(self):
        for field, value in (("reviewer", "someone-else"), ("review_revision", 9),
                             ("project_id", "another"), ("recorded_at", "now")):
            assert self._refusal(_supplied_body(**{field: value})) == \
                route.INPUT_REFUSED_SERVER_OWNED_FIELD, field

    def test_an_unknown_field_is_refused(self):
        assert self._refusal(_supplied_body(extra="x")) == route.INPUT_REFUSED_UNKNOWN_FIELD

    def test_a_missing_required_field_is_refused(self):
        body = _supplied_body()
        del body["rationale"]
        assert self._refusal(body) == route.INPUT_REFUSED_MISSING_FIELD

    def test_a_malformed_state_is_refused(self):
        assert self._refusal(_supplied_body(decision_state="MAYBE")) == \
            route.INPUT_REFUSED_INVALID_FIELD


# ======================================================================================
# C. THE RECONSTRUCTION.
# ======================================================================================
class TestTheReconstruction:
    def test_the_decisions_are_read_before_the_frame(self):
        """J63E8: the ORDER is the consistency guarantee. `current` is monotonic, so reading the
        frame LAST means a frame invalidated between the two reads is absent — nothing is
        applied — instead of a stale frame being combined with a placement made against it."""
        from app.production_review.project_workflow_reconstruction import (
            _member_placements_from_store,
        )

        class _Ordered:
            def __init__(self):
                self.calls = []

            def member_position_decisions_for_project(self, project_id, **kwargs):
                self.calls.append("decisions")
                return []

            def current_project_coordinate_frame(self, project_id):
                self.calls.append("frame")
                return dict(FRAME_ROW)

        store = _Ordered()
        _member_placements_from_store(store, "P", {"005": {"mark": "005"}})
        assert store.calls == ["decisions", "frame"]

    def test_an_invalidation_landing_before_the_frame_read_applies_nothing(self):
        """The frame read happens LAST, so an invalidation that commits in between is observed:
        the frame reads as absent and every placement on it is excluded."""
        from app.production_review.project_workflow_reconstruction import (
            _member_placements_from_store,
        )

        class _InvalidatedBetweenReads:
            def member_position_decisions_for_project(self, project_id, **kwargs):
                return [{"id": "p1", "member_mark": "005", "decision_state": "SUPPLIED",
                         "rationale": "why", "review_revision": 0, "reviewer": "r",
                         "frame_id": FRAME_ID, "x_mm": 1.0, "y_mm": 2.0, "z_mm": 3.0,
                         "rotation_x_deg": 0.0, "rotation_y_deg": 0.0, "rotation_z_deg": 0.0,
                         "evidence_document_id": None, "evidence_page": None}]

            def current_project_coordinate_frame(self, project_id):
                return None          # the invalidation committed before this read

        assert _member_placements_from_store(_InvalidatedBetweenReads(), "P",
                                             {"005": {"mark": "005"}}) == {}

    def _store(self, rows, *, frame=True):
        class _S:
            def member_position_decisions_for_project(self, project_id, **kwargs):
                return rows

            def current_project_coordinate_frame(self, project_id):
                return None if not frame else dict(FRAME_ROW)
        return _S()

    def _row(self, **overrides):
        row = {
            "id": "d1", "member_mark": "005", "decision_state": "SUPPLIED",
            "rationale": "why", "review_revision": 0, "reviewer": "reviewer-1",
            "x_mm": 1000.0, "y_mm": 0.0, "z_mm": 2400.0,
            "rotation_x_deg": 0.0, "rotation_y_deg": 0.0, "rotation_z_deg": 0.0,
            "frame_id": FRAME_ID, "evidence_document_id": None, "evidence_page": None,
        }
        row.update(overrides)
        return row

    def test_a_supplied_decision_becomes_a_genuine_member_placement(self):
        from app.production_review.project_workflow_reconstruction import (
            _member_placements_from_store,
        )
        from app.cad_engine.placement import MemberPlacement

        rows = {"005": {"mark": "005"}}
        placements = _member_placements_from_store(self._store([self._row()]), "P", rows)
        assert isinstance(placements["005"], MemberPlacement)
        assert placements["005"].x == 1000.0 and placements["005"].z == 2400.0

    def test_an_unresolved_decision_supplies_no_placement(self):
        from app.production_review.project_workflow_reconstruction import (
            _member_placements_from_store,
        )

        row = {"id": "d2", "member_mark": "005", "decision_state": "UNRESOLVED",
               "rationale": "why", "review_revision": 0, "reviewer": "reviewer-1",
               "frame_id": None, "evidence_document_id": None, "evidence_page": None}
        placements = _member_placements_from_store(self._store([row]), "P", {"005": {"mark": "005"}})
        assert placements == {}

    def test_a_member_with_no_decision_stays_absent(self):
        from app.production_review.project_workflow_reconstruction import (
            _member_placements_from_store,
        )

        placements = _member_placements_from_store(self._store([]), "P",
                                                   {"005": {"mark": "005"}, "PL018": {}})
        assert placements == {}          # absence stays absence, never a default origin

    def test_a_returned_placement_does_not_mutate_its_inputs(self):
        from app.production_review.project_workflow_reconstruction import (
            _member_placements_from_store,
        )

        rows = {"005": {"mark": "005"}}
        before = dict(rows["005"])
        _member_placements_from_store(self._store([self._row()]), "P", rows)
        assert rows["005"] == before

    def test_the_latest_decision_per_mark_governs(self):
        from app.production_review.project_workflow_reconstruction import (
            _member_placements_from_store,
        )

        rows = [self._row(review_revision=0, x_mm=1.0),
                self._row(review_revision=2, x_mm=99.0)]
        placements = _member_placements_from_store(self._store(rows), "P", {"005": {"mark": "005"}})
        assert placements["005"].x == 99.0


class TestSupersession:
    """J63E4 — the LATEST decision per mark governs, so a later UNRESOLVED decision removes the
    placement, and an older one cannot supersede a newer SUPPLIED decision."""

    def _store(self, rows):
        class _S:
            def member_position_decisions_for_project(self, project_id, **kwargs):
                return list(rows)

            def current_project_coordinate_frame(self, project_id):
                return dict(FRAME_ROW)
        return _S()

    def _row(self, state, revision, mark="005"):
        row = {"id": f"{mark}-{revision}", "member_mark": mark, "decision_state": state,
               "rationale": "why", "review_revision": revision, "reviewer": "reviewer-1",
               "frame_id": None, "evidence_document_id": None, "evidence_page": None}
        if state == "SUPPLIED":
            row.update(x_mm=1.0, y_mm=2.0, z_mm=3.0, rotation_x_deg=0.0, rotation_y_deg=0.0,
                       rotation_z_deg=0.0, frame_id=FRAME_ID)
        return row

    def _project(self, rows, *marks):
        from app.production_review.project_workflow_reconstruction import (
            _member_placements_from_store,
        )

        return _member_placements_from_store(
            self._store(rows), "P", {mark: {"mark": mark} for mark in marks})

    def test_supplied_then_later_unresolved_yields_no_active_placement(self):
        placements = self._project([self._row("SUPPLIED", 0), self._row("UNRESOLVED", 1)], "005")
        assert placements == {}

    def test_an_older_unresolved_does_not_supersede_a_newer_supplied(self):
        placements = self._project([self._row("UNRESOLVED", 0), self._row("SUPPLIED", 1)], "005")
        assert list(placements) == ["005"]

    def test_marks_are_isolated(self):
        placements = self._project(
            [self._row("SUPPLIED", 1, mark="005"), self._row("UNRESOLVED", 2, mark="005"),
             self._row("SUPPLIED", 1, mark="PL018")], "005", "PL018")
        assert list(placements) == ["PL018"]        # 005's history removed it; PL018 stands

    def test_a_decision_for_a_mark_the_project_does_not_have_is_not_applied(self):
        assert self._project([self._row("SUPPLIED", 0, mark="ZZZ")], "005") == {}


# ======================================================================================
# D. THE SURFACES AND THE GUARDS.
# ======================================================================================
class TestTheRouteSurface:
    def test_the_route_is_registered_post_only(self):
        from app.main import app

        methods = [
            tuple(sorted(r.methods)) for r in app.routes
            if getattr(r, "path", None) == route.ROUTE_PATH
        ]
        assert methods == [("POST",)], methods

    def test_the_route_requires_the_existing_credential(self):
        from app.main import app

        response = TestClient(app).post(
            f"/production/review/{PROJECT_ID}/positions", json=_supplied_body())
        assert response.status_code == 401

    def test_the_route_names_none_of_the_forbidden_vocabulary(self):
        j20_words = ("connection", "contract", "package", "candidate", "decision",
                     "blocker", "task", "gate", "resolve", "review-items")
        j29_words = ("member", "placement", "identity")
        lowered = route.ROUTE_PATH.lower()
        assert not [w for w in j20_words + j29_words if w in lowered]
        assert lowered.endswith("/positions")

    def test_the_route_authorizes_before_it_records(self):
        source = MAIN_PATH.read_text()
        start = source.index("def production_member_position_decision")
        body = source[start:start + 900]
        assert "_authorized_project(project_id, reviewer)" in body
        assert "record_member_position(" in body
        assert "reviewer.user_id" in body


class TestTheEvidenceSurface:
    def test_the_page_shows_state_frame_and_provenance_with_readable_units(self):
        import app.production_reviewer_evidence as evidence

        class _Store:
            def current_project_coordinate_frame(self, project_id):
                return dict(FRAME_ROW)

            def member_position_decisions_for_project(self, project_id, **kwargs):
                return [{
                    "id": "d1", "member_mark": "005", "decision_state": "SUPPLIED",
                    "rationale": "measured on site", "review_revision": 0,
                    "reviewer": "reviewer-1", "x_mm": 1000.0, "y_mm": 0.0, "z_mm": 2400.0,
                    "rotation_x_deg": 0.0, "rotation_y_deg": 0.0, "rotation_z_deg": 0.0,
                    "frame_id": FRAME_ID, "evidence_document_id": None, "evidence_page": None,
                }, {
                    "id": "d2", "member_mark": "PL018", "decision_state": "UNRESOLVED",
                    "rationale": "no set-out", "review_revision": 0, "reviewer": "reviewer-1",
                    "frame_id": None, "evidence_document_id": None, "evidence_page": None,
                }]

        class _EmptyReview:
            reconstructed = None
            view = None
            refusal_code = "PROJECT_NOT_FOUND"
            refusal_detail = "no project"
            identity = ()
            coverage = ()

        original_build = evidence.build_workflow_review
        original_matcher = evidence.section_matcher_for_review
        try:
            evidence.build_workflow_review = lambda *a, **k: _EmptyReview()
            # The real matcher seam builds a live catalogue client; stand in for it, since the
            # provenance half of the page is not what this test is about.
            evidence.section_matcher_for_review = lambda: types.SimpleNamespace(
                reference_identity=None)
            view = evidence.build_reviewer_evidence(
                PROJECT_ID, repository=_Store(),
                recorded_state=types.SimpleNamespace(code="NO_REVIEW_RECORDED", revisions=(),
                                                     snapshot=None))
        finally:
            evidence.build_workflow_review = original_build
            evidence.section_matcher_for_review = original_matcher
        html = evidence.render_reviewer_evidence(view)
        assert "SUPPLIED" in html and "UNRESOLVED" in html
        assert "HUMAN_SUPPLEMENTED" in html
        assert "measured on site" in html
        assert "mm" in html and "°" in html
        assert "<form" not in html

    def test_superseded_history_and_revision_are_shown_for_both_tables(self):
        """J63E4: both tables carry the revision, the in-force decision is named, and an
        earlier row is labelled as superseded history rather than silently dropped."""
        import app.production_reviewer_evidence as evidence

        def _identity(mark, revision, name):
            return {"id": f"{mark}-{revision}", "member_mark": mark, "drawing_token": "310UB40",
                    "decision_kind": "RESOLVED_HUMAN", "rationale": "identity reason",
                    "review_revision": revision, "reviewer": "reviewer-1",
                    "resolved_section_name": name, "evidence_document_id": None,
                    "evidence_page": None, "recorded_at": "T"}

        def _position(mark, revision, state):
            row = {"id": f"p{mark}-{revision}", "member_mark": mark, "decision_state": state,
                   "rationale": "position reason", "review_revision": revision,
                   "reviewer": "reviewer-1", "frame_id": FRAME_ID,
                   "evidence_document_id": None, "evidence_page": None, "recorded_at": "T"}
            if state == "SUPPLIED":
                row.update(x_mm=1.0, y_mm=2.0, z_mm=3.0, rotation_x_deg=0.0,
                           rotation_y_deg=0.0, rotation_z_deg=0.0)
            return row

        class _Store:
            def current_project_coordinate_frame(self, project_id):
                return dict(FRAME_ROW)

            def member_section_decisions_for_project(self, project_id, **kwargs):
                return [_identity("005", 1, "310UB40.4"), _identity("005", 0, "OTHER")]

            def member_position_decisions_for_project(self, project_id, **kwargs):
                return [_position("005", 1, "SUPPLIED"), _position("005", 0, "UNRESOLVED")]

        class _EmptyReview:
            reconstructed = None
            view = None
            refusal_code = "PROJECT_NOT_FOUND"
            refusal_detail = "no project"
            identity = ()
            coverage = ()

        original_build = evidence.build_workflow_review
        original_matcher = evidence.section_matcher_for_review
        try:
            evidence.build_workflow_review = lambda *a, **k: _EmptyReview()
            evidence.section_matcher_for_review = lambda: types.SimpleNamespace(
                reference_identity=None)
            view = evidence.build_reviewer_evidence(
                PROJECT_ID, repository=_Store(),
                recorded_state=types.SimpleNamespace(code="NO_REVIEW_RECORDED", revisions=(),
                                                     snapshot=None))
        finally:
            evidence.build_workflow_review = original_build
            evidence.section_matcher_for_review = original_matcher

        html = evidence.render_reviewer_evidence(view)
        assert "In force" in html and "Superseded" in html
        assert "<th>Revision</th>" in html
        assert view.active_decisions == frozenset({("005", 1)})
        assert view.active_positions == frozenset({("005", 1)})
        assert "<form" not in html


class TestTheTablesRenderAligned:
    def test_the_positions_table_has_one_header_per_cell_and_the_right_labels(self):
        """J63E8/D1: the header row carries exactly one `<th>` per `<td>`, so every heading
        labels its own cell — provenance, rationale, reviewer and recorded included."""
        import re
        import types

        import app.production_reviewer_evidence as evidence

        row = {"id": "p1", "member_mark": "005", "decision_state": "SUPPLIED",
               "rationale": "why", "review_revision": 0, "reviewer": "reviewer-1",
               "frame_id": FRAME_ID, "x_mm": 1.0, "y_mm": 2.0, "z_mm": 3.0,
               "rotation_x_deg": 0.0, "rotation_y_deg": 0.0, "rotation_z_deg": 0.0,
               "evidence_document_id": None, "evidence_page": None}

        class _Store:
            def member_position_decisions_for_project(self, project_id, **kwargs):
                return [row]

            def current_project_coordinate_frame(self, project_id):
                return dict(FRAME_ROW)

        class _EmptyReview:
            reconstructed = None
            view = None
            refusal_code = "PROJECT_NOT_FOUND"
            refusal_detail = "no project"
            identity = ()
            coverage = ()

        original_build = evidence.build_workflow_review
        original_matcher = evidence.section_matcher_for_review
        try:
            evidence.build_workflow_review = lambda *a, **k: _EmptyReview()
            evidence.section_matcher_for_review = lambda: types.SimpleNamespace(
                reference_identity=None)
            view = evidence.build_reviewer_evidence(
                PROJECT_ID, repository=_Store(),
                recorded_state=types.SimpleNamespace(code="NO_REVIEW_RECORDED", revisions=(),
                                                     snapshot=None))
        finally:
            evidence.build_workflow_review = original_build
            evidence.section_matcher_for_review = original_matcher

        html = evidence.render_reviewer_evidence(view)
        section = html.split("Recorded placement decisions")[1]
        head, rest = section.split("</thead>", 1)
        body = rest.split("</tbody>")[0]
        headers = re.findall(r"<th>([^<]*)</th>", head)
        cells = re.findall(r"<td>", body)
        assert len(headers) == len(cells), (len(headers), len(cells))
        assert headers[-4:] == ["Provenance", "Rationale", "Reviewer", "Recorded"]
        assert headers.count("Frame") == 1


class TestTheGatesAreIntact:
    def test_no_gate_is_imported_by_the_new_code(self):
        for path in (PURE_MODULE, ROUTE_MODULE):
            source = path.read_text()
            for banned in ("automation_gate", "fabrication_output_gate", "drawing_dispatch",
                           "production_acceptance", "cad_engine.interface",
                           "cad_engine.real_member_adapter", "cadquery"):
                assert banned not in source, (path.name, banned)

    def test_the_pure_module_performs_no_io_and_builds_no_cad(self):
        source = PURE_MODULE.read_text()
        for banned in ("supabase", "requests", "urllib", "open(", "execute("):
            assert banned not in source, banned
        # It names the contract in prose but never imports it: no CadQuery in this module.
        assert "import MemberPlacement" not in source
        assert "cadquery" not in source

    def test_the_route_sets_no_gate_status(self):
        source = ROUTE_MODULE.read_text()
        for banned in ("AUTOMATION_DECISION", "output_status", "verification_status",
                       "review_status =", "bypass"):
            assert banned not in source, banned

    def test_7q_still_refuses_a_nonzero_orientation_the_record_accepted(self):
        """The record stores a human's statement; the gate is what refuses it. This proves the
        restriction still bites for a placement the RECORD happily holds."""
        from app.cad_engine.connection_interface_consistency import (
            _require_supported_rotation_scope,
        )
        from app.cad_engine.errors import GeometryValidationError
        from app.cad_engine.placement import MemberPlacement

        def _assembly(rotation_x):
            member = types.SimpleNamespace(mark="005", placement=MemberPlacement(
                rotation_x=rotation_x))
            return types.SimpleNamespace(
                connection=types.SimpleNamespace(connection_id="C1"),
                location=types.SimpleNamespace(rotation_x=0.0, rotation_y=0.0),
                member_a=member, member_b=member,
            )

        _require_supported_rotation_scope(_assembly(0.0))          # zero is accepted
        with pytest.raises(GeometryValidationError):
            _require_supported_rotation_scope(_assembly(45.0))     # nonzero is refused

    def test_a_missing_placement_is_still_required_by_7aa(self):
        """7AA's own requirement is unchanged: `member_placements` is a mapping it looks a mark
        up in, so an absent mark is still refused. This proves the record does not fabricate
        one — a mark with no decision is simply not in the mapping it is given."""
        import inspect

        from app.cad_engine import automation_pipeline

        source = inspect.getsource(automation_pipeline)
        assert "No member placement was supplied for mark" in source
        assert "a member placement is never inferred" in source


# ======================================================================================
# E. THE MIGRATION.
# ======================================================================================
class TestTheMigration:
    def test_it_is_additive_and_touches_no_existing_table(self):
        sql = MIGRATION_PATH.read_text()
        assert "create table if not exists public.member_position_decisions" in sql
        assert "alter table" not in sql.lower()
        assert "alter table public.steel_members" not in sql.lower()
        assert "steel_members" not in sql.replace("`steel_members`", "")

    def test_it_names_none_of_the_globally_forbidden_substrings_or_tables(self):
        sql = MIGRATION_PATH.read_text()
        assert "J19" not in sql and "production_review" not in sql
        for table in ("connection_review_snapshots", "connection_review_items",
                      "connection_review_item_citations", "member_section_decisions"):
            assert table not in sql, table

    def test_the_insert_guard_serialises_with_invalidation_by_row_lock(self):
        """J63E8/D2: the guarantee is the database's. A BEFORE INSERT trigger takes a SHARE lock
        on the frame row, which CONFLICTS with the invalidation's EXCLUSIVE row lock, so the two
        serialise. Offline this is DDL-read evidence, NOT a live proof of locking."""
        sql = MIGRATION_PATH.read_text()
        assert "member_position_decisions_frame_guard" in sql
        assert "before insert on public.member_position_decisions" in sql
        assert "for share" in sql
        assert "MEMBER_POSITION_REFUSED_FRAME_NOT_CURRENT" in sql
        assert "MEMBER_POSITION_REFUSED_FRAME_NOT_IN_PROJECT" in sql
        # it decides by BOTH id and project, so another project's frame cannot be referenced
        assert "f.id = new.frame_id and f.project_id = new.project_id" in sql

    def test_it_is_authored_and_not_applied(self):
        sql = MIGRATION_PATH.read_text()
        assert "NOT APPLIED" in sql
        assert "references public.project_documents(id)" in sql
        assert "append_only" in sql.lower()
        assert "decision_state in ('SUPPLIED', 'UNRESOLVED')" in sql
        assert "unique (project_id, member_mark, review_revision)" in sql
