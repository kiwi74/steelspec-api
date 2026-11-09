"""
STAGE 7L-R — THE REVIEWER'S OWN ASSEMBLY SELECTION, THROUGH THE REVIEWED RESOLUTION.

WHAT THIS FILE IS
=================
The proof that a HUMAN-supplied `assembly_reference` on the production resolution request is
validated, composed into a project-wide assembly schedule (7L-Q) and handed to the existing
`resolve_project_connection(assembly_schedule=...)` seam (7L-O) — so an assembly schedule reaches
the reviewed multi-member drawing with no new pipeline, no new table and no inference.

The route is driven for real: `resolve_production_connection`, its binding, its claim, its
resumption and its task validation are the genuine ones, with only the collaborator that performs
the DRAWING RESOLUTION stood in for — so what is under test is what the route composed and passed,
not a stub's opinion.

THE TWO RULES
=============
1. THE REVIEWER NAMES THE ASSEMBLY. It is never inferred from the connection package, a
   fabrication mark, a section size, a drawing's proximity or a capture. Absent, the field means
   "no assembly schedule was asked for", and every pre-existing caller resolves exactly as before.
   Present but unusable, it is REFUSED (422): a caller who names the field has asked for a
   schedule, and silence would answer a different question.
2. UNAVAILABLE EVIDENCE IS A REFUSAL, NOT AN EMPTY SCHEDULE. A project whose recorded documents
   cannot be composed refuses (409, about the project's STATE) rather than passing on an empty
   schedule: "the records state nothing about this assembly" and "these records could not be
   composed" are different findings, and the second must never wear the first's clothes.

A006 STAYS BLOCKED. Nothing here resolves PL032's section, merges `054X`/`054x`, or invents a
weight, an attachment or a location. A conflicted schedule reaches the seam AS conflicted.
"""
from __future__ import annotations

import inspect
import json
import os
from pathlib import Path
from types import SimpleNamespace

import pytest

os.environ.setdefault("SUPABASE_URL", "https://stage7lr-selection.test.supabase.co")
os.environ.setdefault("SUPABASE_SERVICE_ROLE_KEY", "stage7lr-placeholder-not-a-credential")

import app.main as main_module  # noqa: E402
import app.production_review_resolution as resolution  # noqa: E402
from app.cad_engine.assembly_schedule import (  # noqa: E402
    ASSEMBLY_SCHEDULE_COMPLETE,
    ASSEMBLY_SCHEDULE_CONFLICTED,
    ASSEMBLY_SCHEDULE_EMPTY,
)
from app.cad_engine.drawing_dispatch import (  # noqa: E402
    OUTPUT_STATUS_BLOCKED_REVIEW,
    dispatch_fabrication_drawing,
)
from app.cad_engine.fabrication_output_gate import (  # noqa: E402
    evaluate_fabrication_output_gate,
)
from app.production_assembly_schedule import (  # noqa: E402
    EVIDENCE_NO_RECORDED_READING,
    NO_DECISIONS,
    EVIDENCE_PROJECT_UNKNOWN,
    AssemblyEvidenceUnavailable,
    assembly_schedule_for_project,
)
from tests.test_automation_gate import _reviewed_package  # noqa: E402
from tests.test_fabrication_output_gate import _pipeline  # noqa: E402
from tests.test_real_world_j23_page_extraction_capture import (  # noqa: E402
    _CaptureTable,
    _record,
)
from tests.test_real_world_j24a_revision_zero_producer import (  # noqa: E402
    _Persisted,
    _drawing,
    _drawing_set,
    _member_rows_for,
)
from tests.test_real_world_j47_production_review_route import _Wired  # noqa: E402

DATA = Path(__file__).resolve().parents[1] / "tests" / "data"

ASSY = "sarsfield_assy_page_extractions.json"
SARSFIELD_FILES = (
    ASSY,
    "sarsfield_fabs_page_extractions.json",
    "sarsfield_ga_page_extractions.json",
    "sarsfield_structural_page_extractions.json",
    "sarsfield_pfc_connection_page_extractions.json",
)
ASSEMBLY = "A006"
#: The project the reviewed resolution is driven under, and the connection it addresses.
PROJECT = "7d9c1f2e-0b1a-4c3d-9e8f-2a4b6c8d0e1f"
PACKAGE = "RP-0001"
TASK = f"{PACKAGE}-T01"


def _pages(name: str) -> list[dict]:
    return json.loads((DATA / name).read_text())


def _store(*capture_files, project=PROJECT, set_id="set-7lr"):
    """A project store recorded from real captures — ONE DRAWING PER DOCUMENT.

    One drawing per document is load-bearing: these documents carry the same page numbers and
    the capture store holds one reading per (drawing, page), so recording them under a single
    drawing would keep one document's page 6 and silently drop the others'.
    """
    table = _CaptureTable()
    drawings, pages = [], []
    for index, name in enumerate(capture_files, start=1):
        document_pages = _pages(name)
        drawing_id = f"drawing-{index}"
        _record(table, document_pages, run=f"run-{index}", drawing=drawing_id,
                drawing_set=set_id, project=project)
        drawings.append(_drawing(set_id, drawing_id, page_count=len(document_pages)))
        pages.extend(document_pages)
    store = _Persisted(
        drawing_sets=[_drawing_set(project, set_id, page_count=len(pages))],
        drawings=drawings, table=table, members=_member_rows_for(pages),
    )
    store.known_projects = (project,)
    return store


def _empty_store(*, project=PROJECT):
    """A project that exists and has recorded NOTHING — readable evidence that is absent."""
    store = _Persisted(drawing_sets=[_drawing_set(project, "set-7lr", page_count=1)],
                       drawings=[_drawing("set-7lr", "drawing-1", page_count=1)],
                       table=_CaptureTable(), members=())
    store.known_projects = (project,)
    return store


def _body(*, assembly=None, revision=0):
    entry = {"task_id": TASK, "task_type": "COMPLETE_REVIEW",
             "answer_type": "APPROVE_REVIEW", "answer": True,
             "evidence": "reviewed against the assembly sheet"}
    body = {"expected_revision": revision, "resolutions": [entry]}
    if assembly is not None:
        body["assembly_reference"] = assembly
    return body


def _run(monkeypatch, tmp_path, *, store=None, assembly=None, captured=None,
         replace_composition=None):
    """The genuine route, driven with the genuine Arkles-shaped harness over a store this file
    supplies. Only `resolve_project_connection` is stood in for, so the schedule the route
    COMPOSED and PASSED is what gets asserted."""
    working = tmp_path / "work"
    working.mkdir(parents=True, exist_ok=True)
    wired = _Wired(monkeypatch, working_dir=working,
                   store=store if store is not None else _store(ASSY), project_id=PROJECT)

    def resolve_project_connection(workflow, **kwargs):
        if captured is not None:
            captured.update(kwargs)
        return wired.auto_state()

    monkeypatch.setattr(resolution, "resolve_project_connection", resolve_project_connection)
    # 7L-V: the route's composition now LOADS the project's decisions. Stood in for here with the
    # explicit "none were read" state, so the route still goes through the SAME
    # `assembly_schedule_for_project` the production route calls, without a store to read from.
    monkeypatch.setattr("app.production_assembly_schedule.approved_decisions_for_project",
                        lambda *a, **k: NO_DECISIONS)
    if replace_composition is not None:
        monkeypatch.setattr(resolution, "assembly_schedule_for_project", replace_composition)
    return wired.run(body=_body(assembly=assembly), package_id=PACKAGE)


# ======================================================================================
# A. THE REQUEST FIELD — the reviewer's own statement, validated as one.
# ======================================================================================
class TestTheRequestField:
    def test_the_field_is_accepted_and_reaches_the_parsed_request(self):
        request = resolution.parse_resolution_request(_body(assembly=" A006 "))
        assert request.assembly_reference == "A006"
        assert "assembly_reference" in resolution.REQUEST_FIELDS

    def test_omitting_it_asks_for_no_schedule_and_is_not_an_error(self):
        assert resolution.parse_resolution_request(_body()).assembly_reference is None

    @pytest.mark.parametrize("bad", ["", "   ", None, 5, [], {}])
    def test_naming_the_field_without_an_assembly_is_refused(self, bad):
        """Present-but-unusable is not the same as absent: a caller who names the field has asked
        for a schedule, and silence would answer a different question."""
        body = _body()
        body["assembly_reference"] = bad
        with pytest.raises(resolution.ResolutionInputRefused) as raised:
            resolution.parse_resolution_request(body)
        assert raised.value.code == resolution.INPUT_REFUSED_ASSEMBLY_REFERENCE

    def test_the_refusal_is_registered_as_an_input_refusal_not_a_route_one(self):
        """A malformed request is a 422; a request the project's STATE refuses is a 409. This is
        the former, and the two vocabularies stay separate."""
        assert resolution.INPUT_REFUSED_ASSEMBLY_REFERENCE in resolution.INPUT_REFUSALS
        assert resolution.INPUT_REFUSED_ASSEMBLY_REFERENCE not in resolution.RESOLUTION_REFUSALS

    def test_the_assembly_is_the_reviewers_to_state_and_not_a_server_owned_field(self):
        assert "assembly_reference" not in resolution.SERVER_OWNED_FIELDS
        assert "assembly_reference" in resolution.REQUEST_FIELDS


# ======================================================================================
# B. THE NAMED ASSEMBLY IS COMPOSED, AND THE SCHEDULE REACHES THE RESOLVER.
# ======================================================================================
class TestTheNamedAssemblyReachesTheSeam:
    def test_a_reviewer_supplied_assembly_is_composed_and_passed_down_the_seam(self, monkeypatch,
                                                                             tmp_path):
        """End to end through the genuine route: the reference the reviewer supplied is composed
        against the project's recorded evidence, and the RESULTING schedule is what the resolver
        is handed."""
        captured: dict = {}
        _run(monkeypatch, tmp_path, store=_store(ASSY), assembly=ASSEMBLY, captured=captured)

        schedule = captured["assembly_schedule"]
        assert schedule is not None
        assert schedule.assembly_reference == ASSEMBLY
        assert schedule.state == ASSEMBLY_SCHEDULE_COMPLETE
        assert [(row.mark, row.section, row.length_mm) for row in schedule.rows] == [
            ("054X", "250x90PFC", 8178),
            ("055X", "230x75PFC", 8314),
            ("CL006", "75x5.0SHS", 150),
            ("PL032", "82x10FL", 218),
            ("PL052", "180x10FL", 180),
        ]

    def test_omitting_the_assembly_passes_no_schedule_at_all(self, monkeypatch, tmp_path):
        captured: dict = {}
        _run(monkeypatch, tmp_path, store=_store(ASSY), captured=captured)
        assert captured["assembly_schedule"] is None

    def test_the_composed_schedule_looks_up_no_catalogue_weight(self, monkeypatch, tmp_path):
        """No live catalogue is introduced anywhere on this path: the route supplies no catalogue
        lookup, so every weight stays unavailable and a sheet would print NOT STATED rather than
        a number nobody authorised."""
        captured: dict = {}
        _run(monkeypatch, tmp_path, store=_store(ASSY), assembly=ASSEMBLY, captured=captured)
        schedule = captured["assembly_schedule"]
        assert all(row.unit_weight_kg_per_m is None for row in schedule.rows)
        assert all(row.total_weight_kg is None for row in schedule.rows)
        assert schedule.total_mass_kg is None

    def test_the_schedule_the_seam_receives_is_the_one_the_builder_consumes(self, monkeypatch,
                                                                          tmp_path):
        """Proof 2, mechanically: the object passed to the resolver converts, unchanged, into the
        multi-member builder's own material-list rows (7L-O's conversion)."""
        import app.drawing_generator.pdf_builder as pdf_builder

        captured: dict = {}
        _run(monkeypatch, tmp_path, store=_store(ASSY), assembly=ASSEMBLY, captured=captured)
        schedule = captured["assembly_schedule"]

        stub = SimpleNamespace(members=tuple(SimpleNamespace(mark=mark)
                                             for mark in schedule.marks))
        rows = pdf_builder._schedule_material_rows(stub, schedule)
        assert [row.mark for row in rows] == list(schedule.marks)
        assert [row.section for row in rows] == [row.section for row in schedule.rows]
        assert [row.length_mm for row in rows] == [float(row.length_mm)
                                                   for row in schedule.rows]

    def test_an_assembly_nothing_states_is_EMPTY_rather_than_refused(self, monkeypatch, tmp_path):
        """EMPTY is a statement about the ASSEMBLY — the evidence was read and places no mark in
        it — and it is a different answer from unreadable evidence."""
        captured: dict = {}
        _run(monkeypatch, tmp_path, store=_store(ASSY), assembly="A999", captured=captured)
        assert captured["assembly_schedule"].state == ASSEMBLY_SCHEDULE_EMPTY

    def test_a_conflicted_schedule_reaches_the_seam_still_conflicted(self, monkeypatch, tmp_path):
        """The route passes the composition's answer through; it does not smooth a contradiction
        into a settled schedule on the way to a drawing.

        The conflicted schedule is 7L-Q's real one — composed from the five recorded Sarsfield
        documents — because a project holding all five cannot be RECONSTRUCTED as a review
        (`RECONSTRUCTION_AMBIGUOUS_DOCUMENT`), which is exactly the document-scoped review versus
        project-wide evidence split this stage sits in.
        """
        conflicted = assembly_schedule_for_project(PROJECT, ASSEMBLY,
                                                   repository=_store(*SARSFIELD_FILES),
                                                decisions=NO_DECISIONS)
        assert conflicted.state == ASSEMBLY_SCHEDULE_CONFLICTED

        captured: dict = {}
        _run(monkeypatch, tmp_path, store=_store(ASSY), assembly=ASSEMBLY, captured=captured,
             replace_composition=lambda *a, **k: conflicted)

        schedule = captured["assembly_schedule"]
        assert schedule is conflicted
        pl032 = next(row for row in schedule.rows if row.mark == "PL032")
        assert pl032.membership_reason == "CONFLICTING_ASSEMBLY"
        assert pl032.conflicts and "'82x10FL'" in pl032.conflicts[0]
        assert schedule.spelling_variants == (("054X", "054x"),)


# ======================================================================================
# C. UNAVAILABLE EVIDENCE REFUSES — IT NEVER BECOMES AN EMPTY SCHEDULE.
# ======================================================================================
class TestUnavailableEvidenceRefuses:
    def _refuse(self, monkeypatch, tmp_path, code=EVIDENCE_NO_RECORDED_READING):
        def unavailable(*args, **kwargs):
            raise AssemblyEvidenceUnavailable(PROJECT, code, "no persisted AI reading")

        return _run(monkeypatch, tmp_path, store=_store(ASSY), assembly=ASSEMBLY,
                    replace_composition=unavailable)

    def test_unreadable_evidence_refuses_the_resolution_rather_than_emptying_it(self, monkeypatch,
                                                                              tmp_path):
        with pytest.raises(resolution.ResolutionRouteRefused) as raised:
            self._refuse(monkeypatch, tmp_path)
        assert raised.value.code == resolution.RESOLUTION_REFUSED_ASSEMBLY_EVIDENCE

    def test_the_refusal_says_which_reason_and_that_it_is_not_an_empty_assembly(self, monkeypatch,
                                                                                tmp_path):
        with pytest.raises(resolution.ResolutionRouteRefused) as raised:
            self._refuse(monkeypatch, tmp_path)
        statement = raised.value.statement
        assert EVIDENCE_NO_RECORDED_READING in statement
        assert "empty assembly" in statement
        assert "A006" in statement

    def test_the_refusal_carries_no_durable_artifact(self, monkeypatch, tmp_path):
        """Nothing was stored, so the refusal must not claim anything was."""
        with pytest.raises(resolution.ResolutionRouteRefused) as raised:
            self._refuse(monkeypatch, tmp_path)
        assert raised.value.durable_artifact_path is None

    def test_the_refusal_is_registered_and_mapped_to_a_conflict_not_a_fault(self):
        """It is about the project's STATE, like a stale revision: 409, never 500, and never a
        422 — the request itself was well formed."""
        code = resolution.RESOLUTION_REFUSED_ASSEMBLY_EVIDENCE
        assert code in resolution.RESOLUTION_REFUSALS
        assert code not in resolution.INPUT_REFUSALS
        assert main_module._status_for_route_refusal(
            resolution.ResolutionRouteRefused(code, "x")) == 409

    def test_the_underlying_boundary_really_does_refuse_those_two_cases(self):
        """The refusal is not a fiction of the route: the boundary raises for an unknown project
        and for a project with no recorded reading, and neither is an empty schedule."""
        with pytest.raises(AssemblyEvidenceUnavailable) as unknown:
            assembly_schedule_for_project("no-such-project", ASSEMBLY,
                                          repository=_store(ASSY), decisions=NO_DECISIONS)
        assert unknown.value.code == EVIDENCE_PROJECT_UNKNOWN

        with pytest.raises(AssemblyEvidenceUnavailable) as unread:
            assembly_schedule_for_project(PROJECT, ASSEMBLY,
                                          repository=_empty_store(), decisions=NO_DECISIONS)
        assert unread.value.code == EVIDENCE_NO_RECORDED_READING


# ======================================================================================
# D. NO GATE IS BYPASSED, AND THE SINGLE-MEMBER PATH IS UNCHANGED.
# ======================================================================================
class TestNoGateIsBypassed:
    def test_a_settled_schedule_cannot_unblock_a_review_dispatch(self, tmp_path):
        """The schedule is presentation only. 7AE decides before any generator is reached, and a
        complete assembly schedule cannot make an unreviewed connection output-eligible."""
        pipeline = _pipeline(_reviewed_package(holes=None))
        gate = evaluate_fabrication_output_gate(pipeline)
        assert gate.decision != "AUTO"  # the fixture's own precondition

        schedule = assembly_schedule_for_project(PROJECT, ASSEMBLY, repository=_store(ASSY),
                                                 decisions=NO_DECISIONS)
        assert schedule.state == ASSEMBLY_SCHEDULE_COMPLETE

        out_dir = tmp_path / "blocked"
        result = dispatch_fabrication_drawing(gate, pipeline, out_dir,
                                              pdf_kwargs={"schedule": schedule})
        assert result.output_status == OUTPUT_STATUS_BLOCKED_REVIEW
        assert result.generated_files == ()
        assert not out_dir.exists()

    def test_resolving_without_an_assembly_passes_no_schedule(self, monkeypatch, tmp_path):
        """The whole pre-existing behaviour, stated as a test: no field, no composition, nothing
        for the drawing path to draw."""
        captured: dict = {}
        _run(monkeypatch, tmp_path, store=_store(ASSY), captured=captured)
        assert captured["assembly_schedule"] is None

    def test_the_resolver_parameter_is_keyword_only_and_defaults_to_none(self):
        from app.cad_engine.project_workflow import resolve_project_connection

        parameters = inspect.signature(resolve_project_connection).parameters
        assert parameters["assembly_schedule"].default is None
        assert parameters["assembly_schedule"].kind == inspect.Parameter.KEYWORD_ONLY

    def test_nothing_in_the_composition_can_reach_a_catalogue(self):
        """Proof 7, mechanically. The boundary takes a catalogue lookup only from its CALLER, and
        the route supplies none — so no section weight is ever looked up on this path, and the
        live-catalogue read that 7L-P's default matcher used to make is gone."""
        import ast

        import app.production_assembly_schedule as module

        source = Path(module.__file__).read_text()
        imported: set[str] = set()
        for node in ast.walk(ast.parse(source)):
            if isinstance(node, ast.Import):
                imported.update(alias.name for alias in node.names)
            elif isinstance(node, ast.ImportFrom):
                imported.add(node.module or "")
        assert not any("catalogue" in name for name in imported)
        assert "section_matcher_for_review" not in source
        assert "section_properties_for: Callable" in source  # taken from the caller only

        # …and the route's own call site passes no catalogue.
        route_source = Path(resolution.__file__).read_text()
        assert "assembly_schedule_for_project(\n                project_id, " \
               "request.assembly_reference, repository=repository," in route_source
