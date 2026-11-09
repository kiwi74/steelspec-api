"""J63G2 (Stage 3C) — THE PLATE-HOLE SOURCE-EVIDENCE CONTRACT.

WHAT THIS PROVES
================
`app.cad_engine.plate_hole_source_evidence` defines and validates the record that binds a plate's
hole evidence to ONE project, plate, drawing and page — the structure that did not exist before
this stage. It refuses a blank or missing identity, a non-closing or malformed chain, a negative or
absurd dimension, an unrecognised issue status and an absent provenance; it PRESERVES competing
dimensions and an unstated datum end rather than resolving them; and it distinguishes a source's
stated issue status from an approval (`FOR_APPROVAL` is not approved).

A migration is authored for it (NOT APPLIED) and its content is asserted from the SQL text below —
source content only, never a claim that PostgreSQL has executed it.

FIXTURES ARE SYNTHETIC. The plate mark `PLSYNTH` and its figures are TEST values, never PL028
engineering facts. PL028 appears only to show the demo constant is NOT an authoritative record.
"""
from __future__ import annotations

import ast
import dataclasses
import os
import re
from pathlib import Path

os.environ.setdefault("SUPABASE_URL", "https://j63g2e.test.supabase.co")
os.environ.setdefault("SUPABASE_SERVICE_ROLE_KEY", "j63g2e-placeholder-not-a-credential")

import pytest  # noqa: E402

from app.cad_engine.plate_hole_source_evidence import (  # noqa: E402
    ISSUE_APPROVED,
    ISSUE_FOR_APPROVAL,
    ISSUE_UNKNOWN,
    SOURCE_BINDING_AXIS_MISMATCH,
    SOURCE_BINDING_DOCUMENT_MISMATCH,
    SOURCE_BINDING_PAGE_MISMATCH,
    SOURCE_BINDING_PLATE_MISMATCH,
    SOURCE_BINDING_PLATE_UNKNOWN,
    SOURCE_BINDING_PROJECT_MISMATCH,
    PlateHoleSourceEvidence,
    is_approved_instruction,
    source_binding_reasons,
    validate_source_evidence,
)

REPO = Path(__file__).resolve().parent.parent
MIGRATION_PATH = (REPO / "supabase" / "migrations"
                  / "20261013000000_j63g2e_plate_hole_source_evidence.sql")

PROJECT = "00000000-0000-4000-8000-000000000001"
PLATE = "PLSYNTH"                          # a SYNTHETIC mark, never PL028
DOCUMENT = "11111111-1111-4111-8111-111111111111"


def _fields(**overrides) -> dict:
    """A valid SYNTHETIC source-evidence record, with any field overridden for one test."""
    fields = dict(
        project_id=PROJECT, plate_mark=PLATE, document_id=DOCUMENT, page_number=1,
        chain_axis="LENGTH", plate_dimension_mm=155.0, chain_mm=(30.0, 125.0),
        provenance="read from the sheet by a reviewer, TEST fixture", issue_status=ISSUE_FOR_APPROVAL,
        competing_dimensions_mm=(30.0, 35.0), datum_end=None, drawing_number="TEST-001",
        revision_label="A", content_sha256=None,
    )
    fields.update(overrides)
    return fields


def _evidence(**overrides) -> PlateHoleSourceEvidence:
    return PlateHoleSourceEvidence(**_fields(**overrides))


# ======================================================================================
# 1. The record's own rules — identity, chain, dimensions, status, provenance.
# ======================================================================================
class TestTheRecordRules:
    def test_a_valid_record_holds_together(self):
        validate_source_evidence(**_fields())

    @pytest.mark.parametrize("field", ["project_id", "plate_mark", "document_id", "provenance"])
    def test_a_blank_identity_or_provenance_is_refused(self, field):
        for blank in ("", "   ", None):
            with pytest.raises(ValueError):
                validate_source_evidence(**_fields(**{field: blank}))

    def test_a_non_positive_or_non_integral_page_is_refused(self):
        for page in (0, -1, True, 1.5, "1", None):
            with pytest.raises(ValueError, match="page_number"):
                validate_source_evidence(**_fields(page_number=page))

    def test_an_unknown_chain_axis_is_refused(self):
        with pytest.raises(ValueError, match="chain_axis"):
            validate_source_evidence(**_fields(chain_axis="AXIS"))

    @pytest.mark.parametrize("dimension", [0.0, -5.0, float("nan"), float("inf"), 1e12, "155"])
    def test_a_bad_plate_dimension_is_refused(self, dimension):
        with pytest.raises(ValueError):
            validate_source_evidence(**_fields(plate_dimension_mm=dimension))

    def test_a_chain_that_does_not_close_is_refused(self):
        with pytest.raises(ValueError, match="does not close"):
            validate_source_evidence(**_fields(chain_mm=(30.0, 120.0)))

    @pytest.mark.parametrize("chain", [(), (0.0, 155.0), (-1.0, 156.0), (float("nan"), 155.0),
                                       155.0, "30,125"])
    def test_a_malformed_chain_is_refused(self, chain):
        with pytest.raises(ValueError):
            validate_source_evidence(**_fields(chain_mm=chain))

    @pytest.mark.parametrize("competing", [(-1.0,), (float("inf"),), (1e12,)])
    def test_a_bad_competing_dimension_is_refused(self, competing):
        with pytest.raises(ValueError):
            validate_source_evidence(**_fields(competing_dimensions_mm=competing))

    def test_empty_competing_dimensions_are_allowed(self):
        validate_source_evidence(**_fields(competing_dimensions_mm=()))

    @pytest.mark.parametrize("end", ["STARTP", "start", "END"])
    def test_an_invalid_datum_end_is_refused(self, end):
        if end == "END":
            validate_source_evidence(**_fields(datum_end="END"))       # a stated end is fine
        else:
            with pytest.raises(ValueError, match="datum_end"):
                validate_source_evidence(**_fields(datum_end=end))

    def test_an_unrecognised_issue_status_is_refused(self):
        with pytest.raises(ValueError, match="issue_status"):
            validate_source_evidence(**_fields(issue_status="MAYBE"))

    @pytest.mark.parametrize("sha", ["abc", "Z" * 64, 64 * "g", "a" * 63])
    def test_a_malformed_content_hash_is_refused(self, sha):
        with pytest.raises(ValueError, match="content_sha256"):
            validate_source_evidence(**_fields(content_sha256=sha))

    def test_a_valid_content_hash_is_accepted(self):
        validate_source_evidence(**_fields(content_sha256="a" * 64))


# ======================================================================================
# 2. Uncertainty and provenance are PRESERVED — never resolved.
# ======================================================================================
class TestUncertaintyIsPreserved:
    def test_competing_dimensions_are_carried_verbatim(self):
        evidence = _evidence(competing_dimensions_mm=(30.0, 35.0))
        assert evidence.competing_dimensions_mm == (30.0, 35.0)

    def test_an_unstated_datum_end_is_carried_as_none(self):
        evidence = _evidence(datum_end=None)
        assert evidence.datum_end is None and evidence.datum_is_stated is False

    def test_a_stated_datum_end_is_reported_as_stated(self):
        assert _evidence(datum_end="START").datum_is_stated is True

    def test_the_record_holds_no_decision_field(self):
        """The record transcribes the source; the decision — which value governs, which end — is a
        SEPARATE record, and this type must not carry it."""
        names = {field.name for field in dataclasses.fields(PlateHoleSourceEvidence)}
        for decision_field in ("dimension_interpretation", "governing_offset_mm",
                               "governing_chain_mm", "decision_kind", "rationale"):
            assert decision_field not in names, decision_field

    def test_the_provenance_is_required_and_kept(self):
        assert _evidence(provenance="captured by reviewer X").provenance == "captured by reviewer X"


class TestIssueStatusIsAFactNotAnApproval:
    def test_for_approval_is_not_an_approved_instruction(self):
        assert is_approved_instruction(_evidence(issue_status=ISSUE_FOR_APPROVAL)) is False

    def test_only_approved_is_an_approved_instruction(self):
        assert is_approved_instruction(_evidence(issue_status=ISSUE_APPROVED)) is True
        assert is_approved_instruction(_evidence(issue_status=ISSUE_UNKNOWN)) is False

    def test_the_property_and_the_function_agree(self):
        for status in (ISSUE_FOR_APPROVAL, ISSUE_APPROVED, ISSUE_UNKNOWN):
            assert _evidence(issue_status=status).approved_instruction \
                == is_approved_instruction(_evidence(issue_status=status))


# ======================================================================================
# 3. Identity binding — project, plate, axis, document, page.
# ======================================================================================
class TestTheBinding:
    def _reasons(self, evidence, **overrides):
        request = dict(project_id=PROJECT, plate_mark=PLATE, chain_axis="LENGTH")
        request.update(overrides)
        return source_binding_reasons(evidence, **request)

    def test_a_matching_record_binds(self):
        assert self._reasons(_evidence()) == ()

    def test_a_project_mismatch_is_refused(self):
        assert self._reasons(_evidence(), project_id="other") == (SOURCE_BINDING_PROJECT_MISMATCH,)

    def test_a_plate_mismatch_is_refused(self):
        assert self._reasons(_evidence(), plate_mark="OTHER") == (SOURCE_BINDING_PLATE_MISMATCH,)

    def test_an_axis_mismatch_is_refused(self):
        assert self._reasons(_evidence(), chain_axis="WIDTH") == (SOURCE_BINDING_AXIS_MISMATCH,)

    def test_a_document_mismatch_is_refused(self):
        assert self._reasons(_evidence(), document_id="another-doc") == \
            (SOURCE_BINDING_DOCUMENT_MISMATCH,)

    def test_a_page_mismatch_is_refused(self):
        assert self._reasons(_evidence(), page_number=9) == (SOURCE_BINDING_PAGE_MISMATCH,)

    def test_a_plate_the_project_does_not_have_is_refused(self):
        assert self._reasons(_evidence(), known_member_marks=("PL01", "PL02")) == \
            (SOURCE_BINDING_PLATE_UNKNOWN,)

    def test_a_plate_the_project_has_binds(self):
        assert self._reasons(_evidence(), known_member_marks=(PLATE, "PL01")) == ()

    def test_every_mismatch_is_reported_at_once(self):
        reasons = source_binding_reasons(
            _evidence(), project_id="x", plate_mark="y", chain_axis="WIDTH",
            document_id="z", page_number=2)
        assert set(reasons) == {SOURCE_BINDING_PROJECT_MISMATCH, SOURCE_BINDING_PLATE_MISMATCH,
                                SOURCE_BINDING_AXIS_MISMATCH, SOURCE_BINDING_DOCUMENT_MISMATCH,
                                SOURCE_BINDING_PAGE_MISMATCH}


# ======================================================================================
# 4. The demo constant is NOT an authoritative record.
# ======================================================================================
class TestTheDemoConstantIsNotAuthoritative:
    def test_no_production_module_constructs_a_source_evidence_record(self):
        """The ONLY module under `app/` that builds a `PlateHoleSourceEvidence` is the record module
        itself, reading a stored row. No repository, no reader of a source document, and above all
        NOT the local demo, turns a constant into an authoritative observation."""
        naming = sorted(
            str(path.relative_to(REPO)) for path in (REPO / "app").rglob("*.py")
            if "PlateHoleSourceEvidence(" in path.read_text(encoding="utf-8"))
        assert naming == ["app/cad_engine/plate_hole_source_evidence.py"], naming
        assert "app/local_demo/app.py" not in naming

    def test_the_demo_detail_is_not_a_source_evidence_record(self):
        source = (REPO / "app" / "local_demo" / "app.py").read_text(encoding="utf-8")
        assert "PL028_HOLE_DETAIL" in source
        assert "PlateHoleSourceEvidence" not in source

    def test_the_evidence_module_is_not_wired_to_readiness_or_a_repository(self):
        """Stage boundary: the evidence contract is separate from the readiness/projection and from
        any database client."""
        tree = ast.parse((REPO / "app" / "cad_engine"
                          / "plate_hole_source_evidence.py").read_text(encoding="utf-8"))
        imports: set[str] = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom) and node.module:
                imports.add(node.module)
            elif isinstance(node, ast.Import):
                imports |= {alias.name for alias in node.names}
        assert not any(module.startswith("app.supabase_client")
                       or module.startswith("app.engineering_data")
                       or module.endswith("readiness") for module in imports), imports


# ======================================================================================
# 5. The migration — SOURCE CONTENT, read offline. Authored, NOT APPLIED.
# ======================================================================================
class TestTheMigration:
    def _sql(self) -> str:
        return MIGRATION_PATH.read_text(encoding="utf-8")

    def test_it_states_its_execution_state(self):
        assert "EXECUTION STATE: AUTHORED, NOT APPLIED" in self._sql()

    def test_it_creates_only_the_one_new_table(self):
        sql = self._sql()
        assert sql.count("create table if not exists") == 1
        assert "create table if not exists public.plate_hole_source_evidence" in sql
        assert "references public.projects(id)" in sql and \
            "references public.project_documents(id)" in sql
        # The only table any `alter table` targets is the new one (enabling RLS on it).
        targets = set(re.findall(r"alter table (?:if exists )?(public\.[a-z0-9_]+)", sql.lower()))
        assert targets <= {"public.plate_hole_source_evidence"}, targets

    def test_the_expected_columns_are_present(self):
        sql = self._sql()
        for column in ("project_id", "plate_mark", "document_id", "page_number", "evidence_revision",
                       "chain_axis", "plate_dimension_mm", "chain_mm", "competing_dimensions_mm",
                       "datum_end", "issue_status", "drawing_number", "revision_label",
                       "content_sha256", "provenance", "recorded_by", "recorded_at"):
            assert column in sql, column

    def test_the_identity_foreign_keys_and_the_uniqueness_scope(self):
        sql = self._sql()
        assert "references public.projects(id)" in sql
        assert "references public.project_documents(id)" in sql
        # The unique key includes the revision: a correction is a new row at a higher revision.
        assert ("unique (project_id, plate_mark, chain_axis, document_id, page_number, "
                "evidence_revision)") in sql
        assert "check (evidence_revision >= 1)" in sql

    def test_the_chain_and_closure_and_status_constraints(self):
        sql = self._sql()
        assert "public.plate_hole_source_chain_valid(chain_mm)" in sql
        assert "public.plate_hole_source_chain_closes(chain_mm, plate_dimension_mm)" in sql
        assert "public.plate_hole_source_dimensions_valid(competing_dimensions_mm)" in sql
        assert "'FOR_APPROVAL', 'FOR_CONSTRUCTION', 'APPROVED', 'UNKNOWN'" in sql
        assert "datum_end is null or datum_end in ('START', 'END')" in sql

    def test_it_carries_the_immutable_helpers(self):
        sql = self._sql()
        for function in ("plate_hole_source_chain_valid", "plate_hole_source_chain_closes",
                         "plate_hole_source_dimensions_valid"):
            assert f"create or replace function public.{function}" in sql, function
        assert "immutable" in sql.lower()

    def test_it_is_append_only_and_locked_down(self):
        sql = self._sql()
        assert "before update or delete on public.plate_hole_source_evidence" in sql
        assert "PLATE_HOLE_SOURCE_REFUSED_APPEND_ONLY" in sql
        assert "enable row level security" in sql
        assert ("revoke all on table public.plate_hole_source_evidence "
                "from public, anon, authenticated") in sql
        assert ("grant insert, select on table public.plate_hole_source_evidence "
                "to service_role") in sql
        assert ("revoke update, delete, truncate on table public.plate_hole_source_evidence "
                "from service_role") in sql
        assert "grant execute on function public.plate_hole_source_chain_closes" in sql

    def test_it_names_none_of_the_globally_forbidden_substrings(self):
        sql = self._sql()
        for forbidden in ("J19", "production_review"):
            assert forbidden not in sql, forbidden

    def test_it_notifies_the_rest_cache_after_commit(self):
        statements = [line.strip().rstrip(";") for line in self._sql().splitlines()
                      if line.strip() and not line.strip().startswith("--")]
        assert statements[-2:] == ["commit", "notify pgrst, 'reload schema'"]

    def test_no_sibling_migration_names_the_new_table(self):
        for path in sorted((REPO / "supabase" / "migrations").glob("*.sql")):
            if path.name == MIGRATION_PATH.name:
                continue
            assert "plate_hole_source_evidence" not in path.read_text(encoding="utf-8"), path.name
