"""J63J1 — THE PLATE-JOINT DECISION RECORD: what it records, and what it REFUSES.

WHAT THIS PROVES
================
`app.cad_engine.plate_joint` records a human's decision about how one plate is joined to one
carrier — the reviewer's OWN WORDS for the joint and the datum, an optional bounded offset, the
evidence and a rationale — in J63E1's own four-kind vocabulary, and refuses every record that
does not hold together.

WHAT IT ALSO PROVES, AND THIS IS THE POINT
==========================================
A SAVED RESOLVED DECISION AUTHORISES NOTHING. No assertion below builds a solid, a placement or a
coordinate, because there is nothing to build from: the record has no coordinate field, the module
imports no CAD library and exposes no placement or projection. Recording a joint and placing a
plate are different acts.

The plate/carrier marks are the real ones (`PL008` on `008`, sheet 008) and the carrier-length
figures are the real ones the sheet states — 4540 mm in its material list and 4541 mm in its
elevation call-out — so the conflict this record must NOT resolve is the genuine one.

OFFLINE: no model call and no database; a static check below pins that the module imports neither.
"""
from __future__ import annotations

import ast
import dataclasses
import inspect
import os
import re

os.environ.setdefault("SUPABASE_URL", "https://plate-joint.test.supabase.co")
os.environ.setdefault("SUPABASE_SERVICE_ROLE_KEY", "plate-joint-placeholder-not-a-credential")

import pytest  # noqa: E402

from app.cad_engine import plate_joint  # noqa: E402
from app.cad_engine.plate_joint import (  # noqa: E402
    DECISION_KINDS,
    DECISION_REJECTED,
    DECISION_RESOLVED_DOCUMENT,
    DECISION_RESOLVED_HUMAN,
    DECISION_UNRESOLVED,
    PlateJointDecision,
    carrier_length_authority,
    validate_joint_decision,
)

PROJECT = "PROJ-SELBY-C1136"
PLATE = "PL008"
CARRIER = "008"                       # the beam PL008 is welded to on sheet 008
PROJECT_MEMBERS = ("008", "PL008", "PL019")
FACE = "welded across the beam's end, fillet all round"
DATUM = "measured from the beam's near end"
DOCUMENT = "Selby Square C1136 sheet 008"
SHEET_LIST_LENGTH_MM = 4540.0         # the sheet's material list
SHEET_CALLOUT_LENGTH_MM = 4541.0      # the sheet's elevation call-out


def _valid(**overrides) -> dict:
    fields = dict(
        project_id=PROJECT, plate_mark=PLATE, carrier_mark=CARRIER,
        decision_kind=DECISION_RESOLVED_HUMAN, rationale="read off sheet 008 VIEW A-A",
        joint_face_statement=FACE, datum_statement=DATUM, datum_offset_mm=None,
        evidence_document_id=None, evidence_page=None)
    fields.update(overrides)
    return fields


def _tree() -> ast.Module:
    """The module's own syntax tree — so the checks below judge its CODE, not its prose."""
    return ast.parse(inspect.getsource(plate_joint))


def _imported_modules() -> set[str]:
    names: set[str] = set()
    for node in ast.walk(_tree()):
        if isinstance(node, ast.Import):
            names.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            names.add(node.module)
    return names


def _numeric_constants() -> set:
    return {node.value for node in ast.walk(_tree())
            if isinstance(node, ast.Constant) and isinstance(node.value, (int, float))
            and not isinstance(node.value, bool)}


def _decide(**overrides) -> PlateJointDecision:
    validate_joint_decision(**_valid(**overrides), known_member_marks=PROJECT_MEMBERS)
    fields = _valid(**overrides)
    fields.pop("known_member_marks", None)
    return PlateJointDecision(**fields)


# ======================================================================================
# 1. The four kinds, and what each honestly is.
# ======================================================================================
class TestTheFourKinds:
    def test_a_resolved_human_decision_records_the_reviewers_own_words(self):
        decision = _decide()
        assert decision.resolved is True
        assert decision.joint_face_statement == FACE       # free text, never a taxonomy value
        assert decision.datum_statement == DATUM
        assert decision.provenance == "HUMAN_SUPPLEMENTED"

    def test_a_resolved_document_decision_carries_its_source(self):
        decision = _decide(decision_kind=DECISION_RESOLVED_DOCUMENT,
                           evidence_document_id=DOCUMENT, evidence_page=8, datum_offset_mm=0.0)
        assert decision.resolved is True and decision.provenance == "HUMAN_REVIEWED"
        assert (decision.evidence_document_id, decision.evidence_page) == (DOCUMENT, 8)

    def test_an_unresolved_decision_records_the_condition_and_names_nothing(self):
        decision = _decide(decision_kind=DECISION_UNRESOLVED, rationale="the sheet states no joint",
                           joint_face_statement=None, datum_statement=None)
        assert decision.resolved is False and decision.provenance is None
        assert decision.joint_face_statement is None and decision.datum_statement is None

    def test_a_rejected_decision_records_the_refusal(self):
        decision = _decide(decision_kind=DECISION_REJECTED, rationale="the printed joint is unusable",
                           joint_face_statement=None, datum_statement=None)
        assert decision.resolved is False and decision.provenance is None

    def test_the_record_is_frozen(self):
        decision = _decide()
        with pytest.raises(dataclasses.FrozenInstanceError):
            decision.joint_face_statement = "something else"   # type: ignore[misc]


# ======================================================================================
# 2. The refusals.
# ======================================================================================
class TestTheRefusals:
    def test_resolved_document_without_its_document_is_refused(self):
        with pytest.raises(ValueError):
            validate_joint_decision(**_valid(decision_kind=DECISION_RESOLVED_DOCUMENT))
        with pytest.raises(ValueError):
            validate_joint_decision(**_valid(decision_kind=DECISION_RESOLVED_DOCUMENT,
                                             evidence_document_id=DOCUMENT))          # no page
        with pytest.raises(ValueError):
            validate_joint_decision(**_valid(decision_kind=DECISION_RESOLVED_DOCUMENT,
                                             evidence_document_id=DOCUMENT, evidence_page=0))

    def test_a_document_on_a_non_document_kind_is_refused(self):
        with pytest.raises(ValueError):
            validate_joint_decision(**_valid(decision_kind=DECISION_UNRESOLVED,
                                             joint_face_statement=None, datum_statement=None,
                                             evidence_document_id=DOCUMENT, evidence_page=8))

    def test_an_empty_rationale_is_refused(self):
        for blank in ("", "   ", None):
            with pytest.raises(ValueError):
                validate_joint_decision(**_valid(rationale=blank))

    def test_a_plate_that_is_its_own_carrier_is_refused(self):
        with pytest.raises(ValueError):
            validate_joint_decision(**_valid(plate_mark=CARRIER))

    def test_an_empty_project_or_mark_is_refused(self):
        for key in ("project_id", "plate_mark", "carrier_mark"):
            with pytest.raises(ValueError):
                validate_joint_decision(**_valid(**{key: "   "}))

    def test_an_unknown_kind_is_refused(self):
        with pytest.raises(ValueError):
            validate_joint_decision(**_valid(decision_kind="APPROVED"))

    @pytest.mark.parametrize("offset", [float("nan"), float("inf"), float("-inf"),
                                        -1.0, True, "0", None])
    def test_an_invalid_offset_is_refused(self, offset):
        if offset is None:
            validate_joint_decision(**_valid(datum_offset_mm=None))     # absent is fine
        else:
            with pytest.raises(ValueError):
                validate_joint_decision(**_valid(datum_offset_mm=offset))

    def test_an_offset_beyond_a_supplied_carrier_length_is_refused(self):
        with pytest.raises(ValueError):
            validate_joint_decision(**_valid(datum_offset_mm=500.0), carrier_length_mm=340.0)
        # ...and accepted when it fits, or when no length is supplied to bound it against
        validate_joint_decision(**_valid(datum_offset_mm=300.0), carrier_length_mm=340.0)
        validate_joint_decision(**_valid(datum_offset_mm=500.0))

    def test_a_non_project_plate_or_carrier_is_rejected(self):
        with pytest.raises(ValueError):
            validate_joint_decision(**_valid(plate_mark="PL999"), known_member_marks=PROJECT_MEMBERS)
        with pytest.raises(ValueError):
            validate_joint_decision(**_valid(carrier_mark="999"), known_member_marks=PROJECT_MEMBERS)
        # with no project list, membership is a question for another authority (never invented)
        validate_joint_decision(**_valid(plate_mark="PL999"))

    @pytest.mark.parametrize("kind", [DECISION_UNRESOLVED, DECISION_REJECTED])
    def test_an_unresolved_or_rejected_decision_may_not_carry_resolved_fields(self, kind):
        for carried in ({"joint_face_statement": FACE}, {"datum_statement": DATUM},
                        {"datum_offset_mm": 0.0}):
            with pytest.raises(ValueError):
                validate_joint_decision(**_valid(decision_kind=kind, **carried))

    @pytest.mark.parametrize("kind", DECISION_KINDS)
    def test_every_kind_is_reachable(self, kind):
        if kind in (DECISION_UNRESOLVED, DECISION_REJECTED):
            validate_joint_decision(**_valid(decision_kind=kind, joint_face_statement=None,
                                             datum_statement=None))
        elif kind == DECISION_RESOLVED_DOCUMENT:
            validate_joint_decision(**_valid(decision_kind=kind, evidence_document_id=DOCUMENT,
                                             evidence_page=8))
        else:
            validate_joint_decision(**_valid(decision_kind=kind))


# ======================================================================================
# 3. A resolved decision authorises nothing.
# ======================================================================================
class TestTheRecordAuthorisesNothing:
    def test_the_module_imports_no_cad_library_and_no_store(self):
        modules = _imported_modules()
        assert not any("cadquery" in module.lower() for module in modules), modules
        for forbidden in ("supabase", "anthropic", "requests", "httpx"):
            assert not any(forbidden in module.lower() for module in modules), modules

    def test_the_module_exposes_no_placement_or_geometry_api(self):
        for name in dir(plate_joint):
            assert not re.search(r"place|geometry|solid|draw|transform|coordinate|render", name), name

    def test_the_record_carries_no_coordinate_or_surface_field(self):
        names = {f.name for f in dataclasses.fields(PlateJointDecision)}
        forbidden = {"x", "y", "z", "rotation_x", "rotation_y", "rotation_z", "surface_reference",
                     "position", "coordinates", "placement", "start", "end"}
        assert names & forbidden == set()

    def test_the_module_never_names_an_end_or_start_surface(self):
        source = inspect.getsource(plate_joint)
        assert re.search(r'["\'](START|END)["\']', source) is None, \
            "END/START are axial end caps and must never stand for a side or web weld"

    def test_a_resolved_decision_projects_to_nothing_buildable(self):
        decision = _decide()                    # a fully resolved, source-backed statement
        assert decision.resolved is True
        assert not hasattr(plate_joint, "project_joint")     # no projection exists at all
        for name in ("_placement", "placement_kwargs", "geometry", "build"):
            assert not hasattr(plate_joint, name), name


# ======================================================================================
# 4. The carrier length is NEVER chosen.
# ======================================================================================
class TestTheCarrierLengthIsNeverChosen:
    def test_the_stated_4540_and_4541_stay_unresolved(self):
        assert carrier_length_authority([SHEET_LIST_LENGTH_MM, SHEET_CALLOUT_LENGTH_MM]) is None

    def test_a_single_stated_length_is_returned_as_is(self):
        assert carrier_length_authority([4540.0]) == 4540.0
        assert carrier_length_authority([]) is None
        assert carrier_length_authority([float("nan"), 4540.0]) == 4540.0   # NaN is not a length

    def test_the_module_contains_no_stated_length_of_its_own(self):
        """The docstring QUOTES the two figures to explain the conflict; the CODE must not carry
        either as a value — so this reads the syntax tree, not the prose."""
        assert 4540.0 not in _numeric_constants()
        assert 4541.0 not in _numeric_constants()

    def test_an_offset_is_bounded_only_by_a_length_the_caller_states(self):
        # no resolved length -> the offset is recorded but bounded by nothing (and no length is
        # invented); a resolved length -> it is enforced
        validate_joint_decision(**_valid(datum_offset_mm=100.0),
                                carrier_length_mm=carrier_length_authority(
                                    [SHEET_LIST_LENGTH_MM, SHEET_CALLOUT_LENGTH_MM]))
        with pytest.raises(ValueError):
            validate_joint_decision(**_valid(datum_offset_mm=9000.0),
                                    carrier_length_mm=carrier_length_authority([4540.0]))
