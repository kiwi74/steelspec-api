"""J63G2 (Stage 1) — the PLATE HOLE DATUM record and its rules.

WHAT THIS PROVES
================
`app.cad_engine.plate_hole_datum.validate_datum_decision` states the SHAPE of a human datum
decision for a plate's hole chain, and refuses anything that does not hold together. The point it
exists for: a decision that names only an END is NOT resolved — the 30/35 mm interpretation must
be explicit, and where that reading says the two are the same offset, the governing offset must be
stated. A reviewer who cannot state the interpretation has only UNRESOLVED.

WHAT THIS DOES NOT DO
=====================
  * It contacts NO database: the validator is pure. There is no repository, no route, no
    projection and no readiness gate in Stage 1, and nothing here asserts any of them.
  * It does not touch the SOURCE record: `PlateHoleDetail` is asserted to carry no reviewer and no
    review revision, and to keep its own unresolved PL028 evidence exactly as it was.

STAGE 1 SCOPE. Recording a decision changes no gate outcome and no drawing.
"""
from __future__ import annotations

import dataclasses
import os
import re
from pathlib import Path

# `app.config` reads its environment at IMPORT time in some sibling modules; a placeholder keeps
# this file importable without a deployment configuration. Nothing here reads a database.
os.environ.setdefault("SUPABASE_URL", "https://j63g2-datum.test.supabase.co")
os.environ.setdefault("SUPABASE_SERVICE_ROLE_KEY", "j63g2-placeholder-not-a-credential")

import pytest  # noqa: E402

from app.cad_engine.plate_hole_datum import (  # noqa: E402
    CHAIN_AXIS_LENGTH,
    CHAIN_AXIS_WIDTH,
    DATUM_END,
    DATUM_START,
    DECISION_REJECTED,
    DECISION_RESOLVED_DOCUMENT,
    DECISION_RESOLVED_HUMAN,
    DECISION_UNRESOLVED,
    INTERPRETATION_DISTINCT,
    INTERPRETATION_SAME,
    PlateHoleDatumDecision,
    validate_datum_decision,
)

PROJECT = "11111111-1111-1111-1111-111111111111"
PLATE = "PL028"
DOCUMENT = "22222222-2222-2222-2222-222222222222"

REPO = Path(__file__).resolve().parent.parent
MIGRATIONS_DIR = REPO / "supabase" / "migrations"
MIGRATION_PATH = MIGRATIONS_DIR / "20261012000000_j63g2_plate_hole_datum_decisions.sql"

#: The source's own competing values for PL028's `30 | 125` chain.
COMPETING = (30.0, 35.0)


def _fields(**overrides) -> dict:
    """A valid RESOLVED_HUMAN decision, with any field overridden for one test."""
    fields = dict(
        project_id=PROJECT,
        plate_mark=PLATE,
        chain_axis=CHAIN_AXIS_LENGTH,
        decision_kind=DECISION_RESOLVED_HUMAN,
        rationale="read the chain from the sheet's own detail.",
        datum_end=DATUM_START,
        datum_end_statement="the 155 mm edge at the START of the detail's own length chain",
        dimension_interpretation=INTERPRETATION_SAME,
        governing_offset_mm=30.0,
        governing_chain_mm=(30.0, 125.0),
        evidence_document_id=None,
        evidence_page=None,
    )
    fields.update(overrides)
    return fields


# ======================================================================================
# 1. Valid decisions — human and document.
# ======================================================================================
class TestValidDecisions:
    def test_a_resolved_human_decision_holds_together(self):
        validate_datum_decision(**_fields())

    def test_a_resolved_document_decision_holds_together(self):
        validate_datum_decision(**_fields(
            decision_kind=DECISION_RESOLVED_DOCUMENT,
            evidence_document_id=DOCUMENT, evidence_page=1))

    def test_a_distinct_dimension_reading_carries_no_governing_offset(self):
        validate_datum_decision(**_fields(
            dimension_interpretation=INTERPRETATION_DISTINCT, governing_offset_mm=None))

    def test_a_distinct_dimension_reading_may_still_state_the_chain(self):
        validate_datum_decision(**_fields(
            dimension_interpretation=INTERPRETATION_DISTINCT, governing_offset_mm=None,
            governing_chain_mm=(30.0, 125.0), plate_along_chain_mm=155.0))

    def test_the_record_reports_resolution_and_provenance(self):
        decision = PlateHoleDatumDecision(
            project_id=PROJECT, plate_mark=PLATE, chain_axis=CHAIN_AXIS_LENGTH,
            decision_kind=DECISION_RESOLVED_HUMAN, rationale="why")
        assert decision.resolved is True and decision.provenance == "HUMAN_SUPPLEMENTED"
        document = dataclasses.replace(decision, decision_kind=DECISION_RESOLVED_DOCUMENT)
        assert document.provenance == "HUMAN_REVIEWED"

    def test_an_unresolved_record_owns_no_value(self):
        decision = PlateHoleDatumDecision(
            project_id=PROJECT, plate_mark=PLATE, chain_axis=CHAIN_AXIS_LENGTH,
            decision_kind=DECISION_UNRESOLVED, rationale="could not be established")
        assert decision.resolved is False and decision.provenance is None


# ======================================================================================
# 2. A resolved decision must be MORE than a named end.
# ======================================================================================
class TestResolvedRequiresTheInterpretation:
    def test_a_resolved_decision_with_no_interpretation_is_refused(self):
        with pytest.raises(ValueError, match="dimension_interpretation"):
            validate_datum_decision(**_fields(dimension_interpretation=None))

    def test_a_resolved_decision_with_no_physical_edge_statement_is_refused(self):
        with pytest.raises(ValueError, match="datum_end_statement"):
            validate_datum_decision(**_fields(datum_end_statement=None))
        with pytest.raises(ValueError, match="datum_end_statement"):
            validate_datum_decision(**_fields(datum_end_statement="   "))

    def test_a_resolved_decision_with_no_datum_end_is_refused(self):
        with pytest.raises(ValueError, match="datum_end"):
            validate_datum_decision(**_fields(datum_end=None))

    @pytest.mark.parametrize("kind", [DECISION_RESOLVED_HUMAN, DECISION_RESOLVED_DOCUMENT])
    def test_both_resolved_kinds_require_the_interpretation(self, kind):
        extra = ({"evidence_document_id": DOCUMENT, "evidence_page": 1}
                 if kind == DECISION_RESOLVED_DOCUMENT else {})
        with pytest.raises(ValueError, match="dimension_interpretation"):
            validate_datum_decision(**_fields(
                decision_kind=kind, dimension_interpretation=None, **extra))


# ======================================================================================
# 3. The governing offset is required — and only where it belongs.
# ======================================================================================
class TestGoverningOffset:
    def test_same_dimension_without_a_governing_offset_is_refused(self):
        with pytest.raises(ValueError, match="governing_offset_mm"):
            validate_datum_decision(**_fields(
                dimension_interpretation=INTERPRETATION_SAME, governing_offset_mm=None))

    def test_distinct_dimension_with_a_governing_offset_is_refused(self):
        """DISTINCT says the other value is NOT this offset, so a governing offset is a
        contradiction and is refused."""
        with pytest.raises(ValueError, match="DISTINCT_DIMENSION"):
            validate_datum_decision(**_fields(
                dimension_interpretation=INTERPRETATION_DISTINCT, governing_offset_mm=35.0))

    def test_a_governing_offset_must_be_one_of_the_source_dimensions(self):
        with pytest.raises(ValueError, match="does not invent a third value"):
            validate_datum_decision(**_fields(
                governing_offset_mm=33.0, competing_dimensions_mm=COMPETING))

    def test_a_governing_offset_that_is_a_source_dimension_is_accepted(self):
        validate_datum_decision(**_fields(
            governing_offset_mm=35.0, competing_dimensions_mm=COMPETING))
        validate_datum_decision(**_fields(
            governing_offset_mm=30.0, competing_dimensions_mm=COMPETING))


# ======================================================================================
# 4. UNRESOLVED and REJECTED carry no resolved-only field.
# ======================================================================================
class TestUnresolvedCarriesNothing:
    def test_a_bare_unresolved_decision_is_valid(self):
        validate_datum_decision(**_fields(
            decision_kind=DECISION_UNRESOLVED, datum_end=None, datum_end_statement=None,
            dimension_interpretation=None, governing_offset_mm=None, governing_chain_mm=None))

    def test_a_bare_rejected_decision_is_valid(self):
        validate_datum_decision(**_fields(
            decision_kind=DECISION_REJECTED, datum_end=None, datum_end_statement=None,
            dimension_interpretation=None, governing_offset_mm=None, governing_chain_mm=None))

    @pytest.mark.parametrize("kind", [DECISION_UNRESOLVED, DECISION_REJECTED])
    @pytest.mark.parametrize("carried", [
        "datum_end", "datum_end_statement", "dimension_interpretation",
        "governing_offset_mm", "governing_chain_mm",
    ])
    def test_every_resolved_only_field_is_refused_on_an_unresolved_decision(self, kind, carried):
        overrides = dict(
            decision_kind=kind, datum_end=None, datum_end_statement=None,
            dimension_interpretation=None, governing_offset_mm=None, governing_chain_mm=None)
        overrides[carried] = {
            "datum_end": DATUM_START,
            "datum_end_statement": "an edge",
            "dimension_interpretation": INTERPRETATION_SAME,
            "governing_offset_mm": 30.0,
            "governing_chain_mm": (30.0, 125.0),
        }[carried]
        with pytest.raises(ValueError, match=carried):
            validate_datum_decision(**_fields(**overrides))


# ======================================================================================
# 5. Malformed, non-finite, negative and out-of-bound values.
# ======================================================================================
class TestNumericValues:
    @pytest.mark.parametrize("bad", [float("nan"), float("inf"), float("-inf"), "30",
                                     True, None])
    def test_a_non_real_governing_offset_is_refused(self, bad):
        with pytest.raises(ValueError):
            validate_datum_decision(**_fields(governing_offset_mm=bad))

    def test_a_negative_governing_offset_is_refused(self):
        with pytest.raises(ValueError, match="not be negative"):
            validate_datum_decision(**_fields(governing_offset_mm=-1.0))

    def test_an_out_of_bound_governing_offset_is_refused(self):
        with pytest.raises(ValueError, match="documented bound"):
            validate_datum_decision(**_fields(governing_offset_mm=1e12))

    @pytest.mark.parametrize("bad", [float("nan"), float("inf"), 0.0, -5.0, "30", None])
    def test_a_malformed_chain_segment_is_refused(self, bad):
        with pytest.raises(ValueError):
            validate_datum_decision(**_fields(governing_chain_mm=(30.0, bad)))

    def test_an_out_of_bound_chain_segment_is_refused(self):
        with pytest.raises(ValueError):
            validate_datum_decision(**_fields(governing_chain_mm=(1e12, 1.0)))


# ======================================================================================
# 6. Evidence is required only for the kind that carries it.
# ======================================================================================
class TestEvidence:
    def test_a_document_decision_with_no_document_is_refused(self):
        with pytest.raises(ValueError, match="must name the source document"):
            validate_datum_decision(**_fields(
                decision_kind=DECISION_RESOLVED_DOCUMENT, evidence_page=1))

    def test_a_document_decision_with_no_page_is_refused(self):
        with pytest.raises(ValueError, match="positive page"):
            validate_datum_decision(**_fields(
                decision_kind=DECISION_RESOLVED_DOCUMENT, evidence_document_id=DOCUMENT))

    def test_a_document_decision_with_a_non_positive_page_is_refused(self):
        with pytest.raises(ValueError, match="positive page"):
            validate_datum_decision(**_fields(
                decision_kind=DECISION_RESOLVED_DOCUMENT,
                evidence_document_id=DOCUMENT, evidence_page=0))

    def test_a_human_decision_may_not_cite_a_document(self):
        with pytest.raises(ValueError, match="carries no document reference"):
            validate_datum_decision(**_fields(evidence_document_id=DOCUMENT, evidence_page=1))

    def test_an_unresolved_decision_may_not_cite_a_document(self):
        with pytest.raises(ValueError, match="carries no document reference"):
            validate_datum_decision(**_fields(
                decision_kind=DECISION_UNRESOLVED, datum_end=None, datum_end_statement=None,
                dimension_interpretation=None, governing_offset_mm=None, governing_chain_mm=None,
                evidence_document_id=DOCUMENT, evidence_page=2))


# ======================================================================================
# 7. The optional governing chain: shape always, closure when the plate dimension is known.
# ======================================================================================
class TestGoverningChain:
    def test_a_chain_that_closes_on_the_plate_dimension_is_accepted(self):
        validate_datum_decision(**_fields(governing_chain_mm=(30.0, 125.0),
                                          plate_along_chain_mm=155.0))

    def test_a_chain_that_does_not_close_is_refused(self):
        with pytest.raises(ValueError, match="does not close"):
            validate_datum_decision(**_fields(governing_chain_mm=(30.0, 120.0),
                                              plate_along_chain_mm=155.0))

    def test_a_reconciled_chain_that_closes_is_accepted(self):
        """35 + 120 = 155 closes; a reviewer who states the reconciled chain may record it."""
        validate_datum_decision(**_fields(governing_offset_mm=35.0,
                                          governing_chain_mm=(35.0, 120.0),
                                          plate_along_chain_mm=155.0,
                                          competing_dimensions_mm=COMPETING))

    def test_an_empty_chain_is_refused(self):
        with pytest.raises(ValueError, match="at least one segment"):
            validate_datum_decision(**_fields(governing_chain_mm=()))

    @pytest.mark.parametrize("bad", ["30,125", 30.0, {"a": 1}])
    def test_a_chain_that_is_not_a_sequence_of_segments_is_refused(self, bad):
        with pytest.raises(ValueError, match="sequence of segment"):
            validate_datum_decision(**_fields(governing_chain_mm=bad))

    def test_a_chain_of_none_states_no_chain_at_all(self):
        """None is an ABSENT chain, not a malformed one: it simply is not stated."""
        validate_datum_decision(**_fields(governing_chain_mm=None))

    def test_a_chain_without_the_plate_dimension_is_checked_for_shape_only(self):
        """No closure is asserted when the plate's own dimension is not supplied — the record
        does not carry it, so the validator must not invent one."""
        validate_datum_decision(**_fields(governing_chain_mm=(999.0, 1.0)))

    def test_closure_uses_the_chain_axis_the_decision_names(self):
        validate_datum_decision(**_fields(
            chain_axis=CHAIN_AXIS_WIDTH,
            dimension_interpretation=INTERPRETATION_SAME, governing_offset_mm=55.0,
            governing_chain_mm=(55.0, 140.0, 55.0), plate_along_chain_mm=250.0))


# ======================================================================================
# 8. The vocabulary and the identity the record stands on.
# ======================================================================================
class TestVocabularyAndIdentity:
    @pytest.mark.parametrize("bad", ["STARTP", "start", "", None])
    def test_an_invalid_datum_end_is_refused(self, bad):
        with pytest.raises(ValueError, match="datum_end"):
            validate_datum_decision(**_fields(datum_end=bad))

    def test_both_datum_ends_are_accepted(self):
        validate_datum_decision(**_fields(datum_end=DATUM_START))
        validate_datum_decision(**_fields(datum_end=DATUM_END))

    @pytest.mark.parametrize("bad", ["LEN", "length", "", None])
    def test_an_invalid_chain_axis_is_refused(self, bad):
        with pytest.raises(ValueError, match="chain_axis"):
            validate_datum_decision(**_fields(chain_axis=bad))

    @pytest.mark.parametrize("bad", ["RESOLVED", "resolved_human", "", None])
    def test_an_invalid_decision_kind_is_refused(self, bad):
        with pytest.raises(ValueError, match="decision_kind"):
            validate_datum_decision(**_fields(decision_kind=bad))

    @pytest.mark.parametrize("bad", ["SAME", "same_dimension", "", None])
    def test_an_invalid_interpretation_is_refused(self, bad):
        with pytest.raises(ValueError, match="dimension_interpretation"):
            validate_datum_decision(**_fields(dimension_interpretation=bad))

    @pytest.mark.parametrize("field", ["project_id", "plate_mark", "rationale"])
    def test_a_blank_required_string_is_refused(self, field):
        for blank in ("", "   ", None):
            with pytest.raises(ValueError):
                validate_datum_decision(**_fields(**{field: blank}))

    def test_a_plate_that_is_not_a_project_member_is_refused(self):
        with pytest.raises(ValueError, match="not a member"):
            validate_datum_decision(**_fields(known_member_marks=("001", "002")))

    def test_a_plate_that_is_a_project_member_is_accepted(self):
        validate_datum_decision(**_fields(known_member_marks=("001", PLATE)))


# ======================================================================================
# 9. The SOURCE record is untouched, and Stage 1 reads nothing.
# ======================================================================================
class TestTheSourceRecordIsSeparate:
    def test_the_source_detail_holds_no_reviewer_and_no_revision(self):
        from app.cad_engine.plate_hole_detail import PlateHoleDetail

        fields = {field.name for field in dataclasses.fields(PlateHoleDetail)}
        assert "reviewer" not in fields and "review_revision" not in fields
        assert "recorded_at" not in fields

    def test_the_source_module_exposes_no_datum_decision_reader(self):
        import app.cad_engine.plate_hole_detail as source

        for name in dir(source):
            assert "decision" not in name.lower(), name

    def test_the_record_module_holds_no_io_and_no_client(self):
        import app.cad_engine.plate_hole_datum as record

        source = open(record.__file__, encoding="utf-8").read().lower()
        for forbidden in ("supabase", "requests", "import cadquery", "def insert",
                          "def select", ".table("):
            assert forbidden not in source, forbidden


# ======================================================================================
# 10. A field required to be ABSENT must be absent — not merely whitespace.
#
# A whitespace-only field is a value the caller SUPPLIED, and the table requires these columns
# to be NULL for an unresolved kind. The validator must refuse it rather than normalise it into
# an absence the database would still reject.
# ======================================================================================
class TestWhitespaceOnlyFieldsAreRefused:
    @pytest.mark.parametrize("kind", [DECISION_UNRESOLVED, DECISION_REJECTED])
    @pytest.mark.parametrize("field", ["datum_end", "datum_end_statement",
                                       "dimension_interpretation"])
    def test_a_whitespace_only_resolved_field_is_refused(self, kind, field):
        overrides = dict(
            decision_kind=kind, datum_end=None, datum_end_statement=None,
            dimension_interpretation=None, governing_offset_mm=None, governing_chain_mm=None)
        overrides[field] = "   "
        with pytest.raises(ValueError, match=field):
            validate_datum_decision(**_fields(**overrides))

    @pytest.mark.parametrize("kind", [DECISION_UNRESOLVED, DECISION_REJECTED])
    def test_a_whitespace_only_evidence_document_is_refused(self, kind):
        with pytest.raises(ValueError, match="document reference"):
            validate_datum_decision(**_fields(
                decision_kind=kind, datum_end=None, datum_end_statement=None,
                dimension_interpretation=None, governing_offset_mm=None, governing_chain_mm=None,
                evidence_document_id="   "))

    @pytest.mark.parametrize("kind", [DECISION_UNRESOLVED, DECISION_REJECTED])
    def test_a_genuinely_empty_unresolved_or_rejected_record_still_passes(self, kind):
        validate_datum_decision(**_fields(
            decision_kind=kind, datum_end=None, datum_end_statement=None,
            dimension_interpretation=None, governing_offset_mm=None, governing_chain_mm=None))


# ======================================================================================
# 11. Optional iterable arguments refuse a non-iterable cleanly.
# ======================================================================================
class TestInvalidIterableArguments:
    @pytest.mark.parametrize("bad", [5, 3.5, object()])
    def test_a_non_iterable_known_member_marks_is_refused(self, bad):
        with pytest.raises(ValueError, match="known_member_marks"):
            validate_datum_decision(**_fields(known_member_marks=bad))

    @pytest.mark.parametrize("bad", [5, 3.5, object()])
    def test_a_non_iterable_competing_dimensions_is_refused(self, bad):
        with pytest.raises(ValueError, match="competing_dimensions_mm"):
            validate_datum_decision(**_fields(
                governing_offset_mm=30.0, competing_dimensions_mm=bad))

    def test_valid_iterables_are_still_accepted(self):
        validate_datum_decision(**_fields(known_member_marks=[PLATE]))
        validate_datum_decision(**_fields(known_member_marks=(PLATE, "001")))
        validate_datum_decision(**_fields(known_member_marks=(m for m in (PLATE, "001"))))
        validate_datum_decision(**_fields(
            governing_offset_mm=30.0, competing_dimensions_mm=[30.0, 35.0]))
        validate_datum_decision(**_fields(
            governing_offset_mm=30.0, competing_dimensions_mm=(v for v in (30.0, 35.0))))


# ======================================================================================
# 12. THE MIGRATION — SOURCE CONTENT, read offline.
#
# These are assertions about the SQL TEXT, not a claim that it has been applied or exercised
# against PostgreSQL. The migration is AUTHORED and NOT APPLIED (Stage 1); the reference for
# the style is J63E1's and J63E2's own migration tests.
# ======================================================================================
class TestTheMigration:
    def _sql(self) -> str:
        return MIGRATION_PATH.read_text(encoding="utf-8")

    def test_it_states_its_execution_state(self):
        assert "EXECUTION STATE: AUTHORED, NOT APPLIED" in self._sql()

    def test_it_alters_no_existing_table(self):
        """`enable row level security` is an ALTER on the NEW table; no EXISTING table is
        touched by any statement in this file."""
        targets = set(re.findall(
            r"alter table (?:if exists )?(public\.[a-z0-9_]+)", self._sql().lower()))
        assert targets <= {"public.plate_hole_datum_decisions"}, targets

    def test_it_names_none_of_the_sibling_decision_tables(self):
        sql = self._sql()
        for table in ("member_section_decisions", "member_position_decisions",
                      "plate_joint_decisions"):
            assert table not in sql, table

    def test_it_names_none_of_the_globally_forbidden_substrings(self):
        sql = self._sql()
        for forbidden in ("J19", "production_review"):
            assert forbidden not in sql, forbidden

    def test_it_creates_only_the_one_new_table_and_no_other(self):
        sql = self._sql()
        assert sql.count("create table if not exists") == 1
        assert "create table if not exists public.plate_hole_datum_decisions" in sql
        assert "public.projects" not in sql
        assert "steel_members" not in sql

    def test_the_expected_columns_are_present(self):
        sql = self._sql()
        for column in ("project_id", "plate_mark", "chain_axis", "decision_kind", "datum_end",
                       "datum_end_statement", "dimension_interpretation", "governing_offset_mm",
                       "governing_chain_mm", "rationale", "evidence_document_id", "evidence_page",
                       "review_revision", "reviewer", "recorded_at"):
            assert column in sql, column

    def test_the_closed_vocabularies_match_the_python_module(self):
        sql = self._sql()
        assert "'RESOLVED_DOCUMENT', 'RESOLVED_HUMAN'" in sql
        assert "'UNRESOLVED', 'REJECTED'" in sql
        assert "chain_axis in ('LENGTH', 'WIDTH')" in sql
        assert "datum_end in ('START', 'END')" in sql
        assert "in ('SAME_DIMENSION', 'DISTINCT_DIMENSION')" in sql

    def test_the_record_level_constraints_are_present(self):
        sql = self._sql()
        for constraint in ("plate_hole_datum_decisions_kind_check",
                           "plate_hole_datum_decisions_axis_check",
                           "plate_hole_datum_decisions_end_check",
                           "plate_hole_datum_decisions_interpretation_check",
                           "plate_hole_datum_decisions_resolution_check",
                           "plate_hole_datum_decisions_offset_check",
                           "plate_hole_datum_decisions_chain_check",
                           "plate_hole_datum_decisions_evidence_check",
                           "plate_hole_datum_decisions_page_check",
                           "plate_hole_datum_decisions_mark_check",
                           "plate_hole_datum_decisions_rationale_check",
                           "plate_hole_datum_decisions_reviewer_check",
                           "plate_hole_datum_decisions_revision_check"):
            assert constraint in sql, constraint

    def test_the_resolution_check_requires_the_interpretation_for_a_resolved_kind(self):
        sql = self._sql()
        assert "datum_end_statement is not null and btrim(datum_end_statement) <> ''" in sql
        assert "dimension_interpretation = 'SAME_DIMENSION'" in sql
        assert "dimension_interpretation = 'DISTINCT_DIMENSION'" in sql
        assert "and governing_offset_mm is not null" in sql
        assert "and governing_offset_mm is null" in sql

    def test_the_evidence_foreign_key_and_the_document_pairing(self):
        sql = self._sql()
        assert "references public.project_documents(id)" in sql
        assert "decision_kind = 'RESOLVED_DOCUMENT'" in sql
        assert "evidence_document_id is not null and evidence_page is not null" in sql

    def test_the_uniqueness_scope_is_project_plate_axis_revision(self):
        assert "unique (project_id, plate_mark, chain_axis, review_revision)" in self._sql()

    def test_it_carries_the_immutable_chain_helper(self):
        sql = self._sql()
        assert "create or replace function public.plate_hole_datum_chain_valid" in sql
        assert "language sql" in sql.lower()
        assert "immutable" in sql.lower()

    def test_it_carries_the_append_only_update_delete_trigger(self):
        sql = self._sql()
        assert "before update or delete on public.plate_hole_datum_decisions" in sql
        assert "PLATE_HOLE_DATUM_REFUSED_APPEND_ONLY" in sql

    def test_the_server_controlled_fields_are_present(self):
        sql = self._sql()
        assert "reviewer" in sql
        assert "timestamptz not null default now()" in sql


class TestNoSiblingMigrationWasModified:
    """This milestone edits no existing migration, so no sibling file may name the new table."""

    def test_no_sibling_migration_names_the_new_table(self):
        for path in sorted(MIGRATIONS_DIR.glob("*.sql")):
            if path.name == MIGRATION_PATH.name:
                continue
            assert "plate_hole_datum" not in path.read_text(encoding="utf-8"), path.name


class TestMigrationPrivileges:
    """The lowest bound the repository's append-only convention allows: the browser roles reach
    nothing, and the server's role may only add a decision and read one. SOURCE-CONTENT only —
    these assert the SQL the migration states, not that PostgreSQL has executed it."""

    def _sql(self) -> str:
        return MIGRATION_PATH.read_text(encoding="utf-8")

    def _flat(self) -> str:
        """The SQL with every run of whitespace collapsed, so a statement split across lines can
        be matched whole — each revoke's grantee list is on the line after the signature."""
        return " ".join(self._sql().split())

    def test_rls_is_enabled(self):
        assert ("alter table public.plate_hole_datum_decisions enable row level security"
                in self._sql())

    def test_the_browser_roles_are_revoked_entirely(self):
        assert ("revoke all on table public.plate_hole_datum_decisions "
                "from public, anon, authenticated") in self._sql()

    def test_no_privilege_is_granted_to_a_browser_role(self):
        sql = self._sql()
        for role in ("to anon", "to authenticated", "to public"):
            assert role not in sql, role

    def test_the_server_role_may_only_insert_and_select(self):
        sql = self._sql()
        assert ("grant insert, select on table public.plate_hole_datum_decisions "
                "to service_role") in sql
        for over_grant in ("grant all", "grant update", "grant delete", "grant truncate"):
            assert over_grant not in sql, over_grant

    def test_update_delete_and_truncate_are_revoked_from_the_server_role(self):
        assert ("revoke update, delete, truncate on table public.plate_hole_datum_decisions "
                "from service_role") in self._sql()

    def test_the_check_helper_is_executable_by_the_server_role(self):
        """The CHECK calls this function at INSERT time, under the INSERTING role, so EXECUTE
        must be revoked from EVERY browser role and retained by the server's role."""
        flat = self._flat()
        assert ("revoke all on function public.plate_hole_datum_chain_valid(numeric[]) "
                "from public, anon, authenticated") in flat
        assert ("grant execute on function public.plate_hole_datum_chain_valid(numeric[]) "
                "to service_role") in flat

    def test_the_append_only_trigger_function_is_revoked_from_the_browser_roles(self):
        assert ("revoke all on function public.plate_hole_datum_decisions_append_only() "
                "from public, anon, authenticated") in self._flat()

    def test_it_notifies_the_rest_cache_after_commit(self):
        statements = [line.strip().rstrip(";") for line in self._sql().splitlines()
                      if line.strip() and not line.strip().startswith("--")]
        assert statements[-2:] == ["commit", "notify pgrst, 'reload schema'"]
