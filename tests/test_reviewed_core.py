"""M1 — the shared reviewed-record core is ONE vocabulary, genuinely USED, and stdlib-only.

WHAT THIS PROVES
================
1. `reviewed_core` imports only the standard library and loads no config/Supabase/CAD/pypdf.
2. The five decision modules and the provenance consumers use the SHARED objects — identity,
   not equal copies — and none of them re-defines the vocabulary locally.
3. The serialized surface (kind order, provenance strings, record field names) is unchanged.
4. The governing-row selector reproduces the two readiness gates' semantics, including refusal
   of a tie, and the revision parser keeps every value it accepted before.
5. `is_plate_family` is exact and fail-closed, and it is the rule the plate-joint readiness gate
   actually calls — proving the live FLAT plate-routing defect is fixed at that seam.
6. A mark-identity projection carries only the evidence the recorded decision states; it never
   invents a part kind, a global identity, or a completed address.

The FLAT test is the regression guard the repository did not previously have: no existing test
fed family "FLAT" through the plate-joint gate.
"""
from __future__ import annotations

import ast
import dataclasses
import os
import subprocess
import sys
from pathlib import Path

import pytest

from app.cad_engine import plate_hole_datum as plate_hole_datum_module
from app.cad_engine import member_assembly_membership_decisions as membership_module
from app.cad_engine import member_mark_identities as mark_module
from app.cad_engine import member_section_identities as section_module
from app.cad_engine import plate_joint as plate_joint_module
from app.cad_engine import plate_joint_readiness as joint_readiness_module
from app.cad_engine import reviewed_core as core
from app.cad_engine import plate_hole_source_evidence as source_evidence_module
from app.cad_engine.member_mark_identities import (
    MemberMarkIdentityDecision,
    project_mark_identities,
)

#: The five modules that each used to restate the four-kind vocabulary.
DECISION_MODULES = (
    mark_module, section_module, plate_hole_datum_module, plate_joint_module,
    membership_module,
)

REPO_ROOT = Path(__file__).resolve().parents[1]
CORE_PATH = REPO_ROOT / "app" / "cad_engine" / "reviewed_core.py"


# --------------------------------------------------------------------------------------
# 1. Dependency boundary — the core is a stdlib leaf.
# --------------------------------------------------------------------------------------
def _imported_roots(path: Path) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    roots: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            roots.update(alias.name.split(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            roots.add((node.module or "").split(".")[0])
    return roots


def test_the_core_imports_only_the_standard_library():
    assert _imported_roots(CORE_PATH) == {"__future__", "dataclasses", "re", "collections",
                                          "typing"}


def test_the_core_loads_no_config_supabase_cad_or_pdf_module():
    code = (
        "import sys\n"
        "import app.cad_engine.reviewed_core\n"
        "forbidden = ('app.config', 'app.supabase_client', 'cadquery', 'OCP', 'pypdf')\n"
        "loaded = [name for name in forbidden if name in sys.modules]\n"
        "assert not loaded, loaded\n"
    )
    env = {k: v for k, v in os.environ.items()
           if not k.startswith(("SUPABASE_", "ANTHROPIC_", "STEELSPEC_"))}
    completed = subprocess.run(
        [sys.executable, "-c", code], cwd=REPO_ROOT, env=env,
        capture_output=True, text=True)
    assert completed.returncode == 0, completed.stderr


# --------------------------------------------------------------------------------------
# 2. One vocabulary — imported, not copied.
# --------------------------------------------------------------------------------------
def test_every_decision_module_uses_the_shared_objects_by_identity():
    for module in DECISION_MODULES:
        assert module.DECISION_KINDS is core.DECISION_KINDS, module.__name__
        assert module.RESOLVED_KINDS is core.RESOLVED_KINDS, module.__name__
        assert module.DECISION_PROVENANCE is core.DECISION_PROVENANCE, module.__name__
        for name in ("DECISION_RESOLVED_DOCUMENT", "DECISION_RESOLVED_HUMAN",
                     "DECISION_UNRESOLVED", "DECISION_REJECTED"):
            assert getattr(module, name) is getattr(core, name), (module.__name__, name)


def test_no_decision_module_restates_the_vocabulary_locally():
    forbidden = {"DECISION_KINDS", "RESOLVED_KINDS", "DECISION_PROVENANCE",
                 "DECISION_RESOLVED_DOCUMENT", "DECISION_RESOLVED_HUMAN",
                 "DECISION_UNRESOLVED", "DECISION_REJECTED", "PROVENANCE_NONE"}
    for module in DECISION_MODULES:
        tree = ast.parse(Path(module.__file__).read_text(encoding="utf-8"))
        assigned = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Assign):
                assigned.update(t.id for t in node.targets if isinstance(t, ast.Name))
            elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
                assigned.add(node.target.id)
        assert not (assigned & forbidden), (module.__name__, sorted(assigned & forbidden))


def test_provenance_consumers_use_the_shared_labels():
    from app.cad_engine import attachment_placement, member_hole_group, member_positions
    from app.cad_engine import reviewed_connection_specification

    assert attachment_placement.PROVENANCE_HUMAN_REVIEWED is core.PROVENANCE_HUMAN_REVIEWED
    assert attachment_placement.PROVENANCE_DERIVED_FROM_ATTACHMENT_PLACEMENTS \
        is core.PROVENANCE_DERIVED_FROM_ATTACHMENT_PLACEMENTS
    assert member_hole_group.PROVENANCE_HUMAN_SUPPLEMENTED \
        is core.PROVENANCE_HUMAN_SUPPLEMENTED
    assert member_positions.PROVENANCE_HUMAN_SUPPLIED \
        is core.PROVENANCE_HUMAN_SUPPLEMENTED
    assert reviewed_connection_specification.PROVENANCE_HUMAN_REVIEWED \
        is core.PROVENANCE_HUMAN_REVIEWED
    assert reviewed_connection_specification.PROVENANCE_AI_EXTRACTED == "AI_EXTRACTED"


def test_the_store_read_types_share_the_marker_without_changing_their_fields():
    for cls, fields in (
        (plate_hole_datum_module.PlateHoleDatumDecisionRead, ("decisions", "store_read")),
        (joint_readiness_module.JointDecisionRead, ("decisions", "store_read")),
        (source_evidence_module.PlateHoleSourceEvidenceRead, ("evidence", "store_read")),
    ):
        assert issubclass(cls, core.StoreRead)
        assert tuple(f.name for f in dataclasses.fields(cls)) == fields
    read = joint_readiness_module.JointDecisionRead(decisions=(), store_read=False)
    assert read.answered is False
    assert dataclasses.asdict(read) == {"decisions": (), "store_read": False}


# --------------------------------------------------------------------------------------
# 3. Serialization surface unchanged.
# --------------------------------------------------------------------------------------
def test_the_serialized_vocabulary_is_unchanged():
    assert core.DECISION_KINDS == (
        "RESOLVED_DOCUMENT", "RESOLVED_HUMAN", "UNRESOLVED", "REJECTED")
    assert core.RESOLVED_KINDS == ("RESOLVED_DOCUMENT", "RESOLVED_HUMAN")
    assert core.DECISION_PROVENANCE == {
        "RESOLVED_DOCUMENT": "HUMAN_REVIEWED",
        "RESOLVED_HUMAN": "HUMAN_SUPPLEMENTED",
        "UNRESOLVED": None,
        "REJECTED": None,
    }
    assert core.PROVENANCE_DERIVED_FROM_ATTACHMENT_PLACEMENTS \
        == "DERIVED_FROM_ATTACHMENT_PLACEMENTS"


# --------------------------------------------------------------------------------------
# 4. Governing row and revision parsing.
# --------------------------------------------------------------------------------------
def test_the_revision_parser_keeps_every_value_it_previously_accepted():
    assert core.revision_of({"r": 3}, "r") == 3
    assert core.revision_of({"r": "3"}, "r") == 3
    # `^\d+$` matches before a trailing newline; the old parsers accepted this.
    assert core.revision_of({"r": "3\n"}, "r") == 3
    assert core.revision_of({"r": True}, "r") is None
    assert core.revision_of({"r": 3.0}, "r") is None
    assert core.revision_of({"r": "-1"}, "r") is None
    assert core.revision_of({"r": ""}, "r") is None
    assert core.revision_of({}, "r") is None


def test_governing_row_reproduces_the_readiness_semantics():
    assert core.governing_row([]).reason == core.GOVERNING_NO_ROWS
    assert core.governing_row([{"x": 1}, "not-a-row"]).reason \
        == core.GOVERNING_NO_USABLE_REVISION

    winner = core.governing_row([{"id": "a", "review_revision": 1},
                                 {"id": "b", "review_revision": "2"}])
    assert winner.governs and winner.row["id"] == "b" and winner.revision == 2

    tied = core.governing_row([{"id": "a", "review_revision": 3},
                               {"id": "b", "review_revision": 3}])
    assert tied.reason == core.GOVERNING_AMBIGUOUS
    assert tied.count == 2 and tied.revision == 3 and tied.row is None

    # A row without a usable revision cannot govern, but does not make the set empty.
    dropped = core.governing_row([{"id": "a", "review_revision": "x"},
                                  {"id": "b", "review_revision": 4}])
    assert dropped.row["id"] == "b"


def test_both_readiness_gates_use_the_shared_selector():
    import inspect
    for module in (joint_readiness_module, plate_hole_datum_module):
        pass
    from app.cad_engine import plate_hole_datum_readiness as datum_readiness
    for module in (joint_readiness_module, datum_readiness):
        source = inspect.getsource(module)
        assert "governing_row(" in source, module.__name__
        assert "_revision_of" not in source, module.__name__


# --------------------------------------------------------------------------------------
# 5. Plate-family classification — exact, fail-closed, and actually used.
# --------------------------------------------------------------------------------------
class _FamilyMatcher:
    def __init__(self, families):
        self._families = families

    def match(self, token):
        family = self._families.get(token)
        return None if family is None else {"family": family}


def _flat_connection_rows():
    return {
        "PL008": {"section_name": "180x20FL"},
        "005": {"section_name": "310UB40"},
    }


def test_is_plate_family_is_exact_and_fail_closed():
    for family in ("PL", "FL", "FLAT"):
        assert core.is_plate_family(family) is True
    for family in ("UB", "UC", "PFC", "EA", "SHS", "RHS", "OTHER", "", "flat", "Flat",
                   " FLAT ", "FLAT\n", "fl", "pl", "PL008", "250X90PFC", "FLATX", None, 7,
                   True, ("PL",), {"family": "PL"}):
        assert core.is_plate_family(family) is False, family


def test_the_plate_family_set_is_pinned_to_the_cad_projection():
    from app.cad_engine.sections import CAD_FAMILY_PROJECTION
    assert set(core.PLATE_CATALOGUE_FAMILIES) == {"PL", "FL"} | set(CAD_FAMILY_PROJECTION)


def test_the_joint_readiness_gate_classifies_a_live_flat_plate_as_a_plate():
    matcher = _FamilyMatcher({"180x20FL": "FLAT", "310UB40": "UB"})
    assert joint_readiness_module.plate_marks_in_connection(
        _flat_connection_rows(), matcher) == ("PL008",)


def test_the_joint_readiness_gate_still_refuses_unknown_and_non_plate_families():
    for family in ("OTHER", None):
        matcher = _FamilyMatcher({"180x20FL": family, "310UB40": "UB"})
        assert joint_readiness_module.plate_marks_in_connection(
            _flat_connection_rows(), matcher) == ()
    # A mark that merely starts with PL is not evidence of a plate.
    rows = {"PL-X": {"section_name": "310UB40"}, "005": {"section_name": "310UB40"}}
    assert joint_readiness_module.plate_marks_in_connection(
        rows, _FamilyMatcher({"310UB40": "UB"})) == ()


def test_the_gate_calls_the_shared_rule_and_not_a_private_copy(monkeypatch):
    assert joint_readiness_module.is_plate_family is core.is_plate_family
    assert joint_readiness_module.PLATE_FAMILIES is core.PLATE_CATALOGUE_FAMILIES

    matcher = _FamilyMatcher({"180x20FL": "FLAT", "310UB40": "UB"})
    assert joint_readiness_module.plate_marks_in_connection(
        _flat_connection_rows(), matcher) == ("PL008",)

    # Mutation proof: if the gate kept a private rule, replacing the shared predicate would
    # change nothing. It changes the classification, so the shared object is what it calls.
    monkeypatch.setattr(joint_readiness_module, "is_plate_family", lambda family: False)
    assert joint_readiness_module.plate_marks_in_connection(
        _flat_connection_rows(), matcher) == ()


def test_the_gate_contains_no_second_family_rule():
    source = Path(joint_readiness_module.__file__).read_text(encoding="utf-8")
    tree = ast.parse(source)
    tuples = [ast.literal_eval(node) for node in ast.walk(tree)
              if isinstance(node, ast.Tuple)
              and all(isinstance(elt, ast.Constant) for elt in node.elts)]
    assert ("PL", "FL") not in tuples
    assert ("FL", "PL") not in tuples
    assert "is_plate_family(" in source


# --------------------------------------------------------------------------------------
# 6. Part identity — evidence only, no invented kind or global identity.
# --------------------------------------------------------------------------------------
def _decision(**kwargs):
    defaults = dict(
        candidate_marks=("PL008",), decision_kind=core.DECISION_RESOLVED_HUMAN,
        rationale="reviewed on the drawing", review_revision=1, reviewer="reviewer",
        canonical_mark="PL008",
    )
    defaults.update(kwargs)
    return MemberMarkIdentityDecision(**defaults)


def test_a_decision_carries_its_own_evidence_address():
    projection = project_mark_identities(
        [_decision(evidence_document_id="doc-17", evidence_page=17)])
    assert projection.source_evidence_of("PL008") == core.DecisionEvidenceAddress(
        document_id="doc-17", page=17)


def test_an_undecided_or_unevidenced_mark_has_no_address():
    assert project_mark_identities([]).source_evidence_of("PL008") is None
    projection = project_mark_identities([_decision()])
    assert projection.source_evidence_of("PL008") is None


def test_a_repeated_mark_is_not_given_a_global_identity():
    # The same mark on two pages is two addresses; the projection merges SPELLINGS by decision,
    # and the later decision's own address governs. Nothing is invented across pages.
    projection = project_mark_identities([
        _decision(evidence_document_id="doc-17", evidence_page=17),
        _decision(review_revision=2, evidence_document_id="doc-27", evidence_page=27),
    ])
    identity, decision = projection.identity_of("PL008")
    assert identity == "PL008"
    assert decision.review_revision == 2
    assert projection.source_evidence_of("PL008").page == 27
    # An undecided mark is still itself, with no decision and no address.
    assert projection.identity_of("PL041") == ("PL041", None)
    assert projection.source_evidence_of("PL041") is None


def test_the_evidence_address_refuses_incomplete_values():
    for kwargs in ({"document_id": "", "page": 1}, {"document_id": "d", "page": 0},
                   {"document_id": "d", "page": True}, {"document_id": "d", "page": "1"}):
        with pytest.raises(ValueError):
            core.DecisionEvidenceAddress(**kwargs)
