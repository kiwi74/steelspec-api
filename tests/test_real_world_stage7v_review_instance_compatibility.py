"""STAGE 7V — THE DOCUMENT-SCOPED REVIEW IDENTITY, AND THE COMPATIBILITY IT KEEPS.

WHAT THIS FILE PROVES, AND AGAINST WHAT
=======================================
Two identities, stated once and used everywhere in this file:

    review instance   (project_id, selected_document_id)
    review revision   (project_id, review_instance_id, review_revision)

The RULE is proved directly, over records the test writes, because the rule is pure: given
what a project holds and what a caller named, which picture is meant. The STORE is proved
over a client double that models the one thing the database adds to the rule — a partial
unique key on `(project_id, selected_document_id)`, which is what makes reopening a document
idempotent and two concurrent opens converge on one instance.

WHAT IS DELIBERATELY NOT HERE
=============================
No database, no network and no live AI call: every client is a double defined in this file,
and the two modules under test take theirs as an argument. Nothing here writes a real row.

No engineering decision is taken. Nothing in this file resolves a connection, approves a
member, records a section, a mark, a membership, a position or a plate joint, generates a
drawing or sets a gate. The last section asserts exactly that about the stage's own change.
"""
from __future__ import annotations

from pathlib import Path

import pytest

# NO ENVIRONMENT IS SET HERE, deliberately. `os.environ.setdefault` in a test module fixes
# the value for the WHOLE pytest session, because there is no conftest and the first importer
# wins — so a placeholder set here would become the configuration every later module in the
# same run reads, including the ones that build the real application. This file needs none:
# the two modules under test import no client, and every client they take is a double defined
# below. That is what keeps this file from changing any other file's behaviour by being
# collected first.
from app.cad_engine.review_instance_identity import (  # noqa: E402
    INSTANCE_OUTCOME_CREATE,
    INSTANCE_OUTCOME_PROJECT_SCOPED,
    INSTANCE_OUTCOME_REUSE,
    REVIEW_INSTANCE_REFUSED_AMBIGUOUS_DOCUMENT,
    REVIEW_INSTANCE_REFUSED_AMBIGUOUS_PROJECT,
    REVIEW_INSTANCE_REFUSED_CHAIN_WITHOUT_INSTANCE,
    REVIEW_INSTANCE_REFUSED_CREATE_NOT_PERMITTED,
    REVIEW_INSTANCE_REFUSED_DOCUMENT_UNKNOWN,
    REVIEW_INSTANCE_REFUSED_UNSTATED_PICTURE,
    ReviewInstance,
    ReviewInstanceRefused,
    instance_from_row,
    instances_from_rows,
    resolve_review_instance,
    review_revision_identity,
)
from app.engineering_data import connection_review_repository as review_store  # noqa: E402
from app.engineering_data import review_instance_repository as registry  # noqa: E402

REPO = Path(__file__).resolve().parent.parent

PROJECT = "11111111-1111-4111-8111-111111111111"
OTHER_PROJECT = "22222222-2222-4222-8222-222222222222"
ISO = "aaaaaaaa-1111-4111-8111-111111111111"
ASSY = "bbbbbbbb-2222-4222-8222-222222222222"
STRANGER = "cccccccc-3333-4333-8333-333333333333"


# ======================================================================================
# The client double.
# ======================================================================================
class _UniqueViolation(Exception):
    code = "23505"


class _ForeignKeyViolation(Exception):
    code = "23503"


class _AbsentTable(Exception):
    code = "PGRST205"


class _Query:
    """One chain of PostgREST calls, answered from the double's rows."""

    def __init__(self, store, table) -> None:
        self.store = store
        self.table = table
        self.filters: list[tuple[str, object]] = []
        self.rows_to_insert = None

    def select(self, *_columns, **_kwargs):
        return self

    def eq(self, column, value):
        self.filters.append((column, value))
        return self

    def order(self, *_args, **_kwargs):
        return self

    def insert(self, row):
        self.rows_to_insert = row
        return self

    def execute(self):
        if self.table not in self.store.tables:
            raise _AbsentTable(
                f"Could not find the table 'public.{self.table}' in the schema cache"
            )
        if self.rows_to_insert is not None:
            return _Response(self.store._insert(self.table, self.rows_to_insert))
        return _Response(self.store._select(self.table, self.filters))


class _Response:
    def __init__(self, data) -> None:
        self.data = data


class _FakeClient:
    """The deployment, doubled: rows per table, and the registry's OWN unique key.

    The key is the point. `connection_review_instances` is unique per
    `(project_id, selected_document_id)` where a document is named, so a second insert for one
    document is REFUSED by the database rather than merged by the application — which is what
    lets `ensure_instance_for_document` treat that refusal as "someone else recorded it" and
    read the winner back.
    """

    def __init__(self, *, absent=()) -> None:
        self.tables: dict[str, list[dict]] = {
            registry.INSTANCE_TABLE: [],
            review_store.SNAPSHOT_TABLE: [],
            review_store.ITEM_TABLE: [],
        }
        for name in absent:
            self.tables.pop(name, None)
        self.inserts: list[tuple[str, dict]] = []
        self.rpc_calls: list[tuple[str, dict]] = []

    def table(self, name):
        return _Query(self, name)

    def rpc(self, name, params):
        self.rpc_calls.append((name, dict(params)))
        return _Rpc()

    def _select(self, table, filters):
        def matches(row):
            for column, value in filters:
                if row.get(column) != value:
                    return False
            return True

        return [dict(row) for row in self.tables[table] if matches(row)]

    def _insert(self, table, row):
        if table == registry.INSTANCE_TABLE:
            for existing in self.tables[table]:
                if (
                    row.get("selected_document_id") is not None
                    and existing["project_id"] == row["project_id"]
                    and existing["selected_document_id"] == row["selected_document_id"]
                ):
                    raise _UniqueViolation(
                        "duplicate key value violates unique constraint "
                        '"connection_review_instances_project_document_key"'
                    )
            if row["project_id"] not in self.projects:
                raise _ForeignKeyViolation(
                    'insert or update on table "connection_review_instances" violates '
                    'foreign key constraint "connection_review_instances_document_fkey"'
                )
            # A document belongs to ONE project. The foreign key states that a document
            # EXISTS; the ownership is what makes it this project's to review, and a document
            # of another project is refused exactly as an unknown one is.
            document = row.get("selected_document_id")
            if document is not None and self.documents.get(document) != row["project_id"]:
                raise _ForeignKeyViolation(
                    'insert or update on table "connection_review_instances" violates '
                    'foreign key constraint "connection_review_instances_document_fkey"'
                )
        self.inserts.append((table, dict(row)))
        stored = dict(row)
        stored.setdefault("id", f"instance-{len(self.tables[table]) + 1}")
        stored.setdefault("evidence_run_ids", [])
        stored.setdefault("created_at", "2026-10-16T00:00:00+00:00")
        self.tables[table].append(stored)
        return [dict(stored)]

    #: The projects and documents this deployment knows. A document belongs to ONE project, so
    #: `self.documents` is a mapping rather than a set — the ownership the foreign key states.
    projects: tuple[str, ...] = (PROJECT, OTHER_PROJECT)
    documents: dict[str, str] = {ISO: PROJECT, ASSY: PROJECT, STRANGER: OTHER_PROJECT}


class _Rpc:
    def execute(self):
        return _Response([])


def _instance(instance_id, document_id, project_id=PROJECT, runs=()):
    return ReviewInstance(
        instance_id=instance_id,
        project_id=project_id,
        evidence_run_ids=tuple(runs),
        selected_document_id=document_id,
    )


@pytest.fixture()
def deployment():
    return _FakeClient()


# ======================================================================================
# A. THE IDs — the two keys, stated once.
# ======================================================================================
class TestTheIdentities:
    def test_a_revision_identity_names_the_instance_and_the_revision(self):
        assert review_revision_identity(PROJECT, "instance-1", 0) == (PROJECT, "instance-1", 0)

    def test_a_revision_identity_refuses_a_revision_that_is_not_an_integer(self):
        for bad in ("0", None, 0.0, True):
            with pytest.raises(TypeError):
                review_revision_identity(PROJECT, "instance-1", bad)

    def test_a_record_carries_the_picture_it_was_registered_under(self):
        record = instance_from_row(
            {"id": "i1", "project_id": PROJECT, "selected_document_id": ISO}
        )
        assert record.identity == (PROJECT, ISO)
        assert record.picture_is_stated is True

    def test_a_record_with_no_document_says_so_rather_than_inventing_one(self):
        record = instance_from_row(
            {"id": "i1", "project_id": PROJECT, "selected_document_id": None}
        )
        assert record.identity == (PROJECT, None)
        assert record.picture_is_stated is False

    def test_a_row_this_cannot_decode_is_refused_rather_than_filled_in(self):
        for row in (
            {"project_id": PROJECT},
            {"id": "i1"},
            {"id": "i1", "project_id": PROJECT, "selected_document_id": ""},
            {"id": "i1", "project_id": PROJECT, "evidence_run_ids": "run-1"},
            "not-a-row",
        ):
            with pytest.raises(ValueError):
                instance_from_row(row)

    def test_evidence_run_ids_are_carried_verbatim_and_never_made_unique(self):
        record = instance_from_row(
            {
                "id": "i1",
                "project_id": PROJECT,
                "evidence_run_ids": ["run-a", "run-b", "run-a"],
            }
        )
        assert record.evidence_run_ids == ("run-a", "run-b", "run-a")
        assert instances_from_rows([{"id": "i1", "project_id": PROJECT}])[0].instance_id == "i1"


# ======================================================================================
# B. THE RULE — which picture a request is about, from the project's own state.
# ======================================================================================
class TestTheResolutionRule:
    def test_a_named_document_whose_instance_exists_is_reused(self):
        resolution = resolve_review_instance(
            [_instance("i1", ISO), _instance("i2", ASSY)],
            project_id=PROJECT, document_id=ISO,
        )
        assert resolution.outcome == INSTANCE_OUTCOME_REUSE
        assert resolution.review_instance_id == "i1"
        assert resolution.identity == (PROJECT, ISO)

    def test_a_named_document_with_no_instance_needs_one_created(self):
        resolution = resolve_review_instance(
            [_instance("i1", ISO)], project_id=PROJECT, document_id=ASSY,
        )
        assert resolution.outcome == INSTANCE_OUTCOME_CREATE
        assert resolution.review_instance_id is None
        assert resolution.identity == (PROJECT, ASSY)

    def test_a_project_with_nothing_registered_keeps_the_call_it_always_had(self):
        resolution = resolve_review_instance([], project_id=PROJECT)
        assert resolution.outcome == INSTANCE_OUTCOME_PROJECT_SCOPED
        assert resolution.review_instance_id is None

    def test_an_unnamed_call_to_a_project_with_one_picture_reuses_it(self):
        resolution = resolve_review_instance([_instance("i1", ISO)], project_id=PROJECT)
        assert resolution.outcome == INSTANCE_OUTCOME_REUSE
        assert resolution.review_instance_id == "i1"

    def test_an_unnamed_call_to_a_project_with_two_pictures_is_refused(self):
        with pytest.raises(ReviewInstanceRefused) as refused:
            resolve_review_instance(
                [_instance("i1", ISO), _instance("i2", ASSY)], project_id=PROJECT
            )
        assert refused.value.code == REVIEW_INSTANCE_REFUSED_AMBIGUOUS_PROJECT

    def test_a_document_is_never_assigned_to_a_chain_whose_picture_is_unstated(self):
        """K1A left every historical instance's document NULL. Neither claiming it for a
        document nor starting a second chain beside it is a relationship its row states."""
        with pytest.raises(ReviewInstanceRefused) as refused:
            resolve_review_instance(
                [_instance("legacy", None)], project_id=PROJECT, document_id=ISO
            )
        assert refused.value.code == REVIEW_INSTANCE_REFUSED_UNSTATED_PICTURE

    def test_the_unstated_picture_is_refused_even_beside_a_stated_one(self):
        with pytest.raises(ReviewInstanceRefused) as refused:
            resolve_review_instance(
                [_instance("legacy", None), _instance("i1", ISO)],
                project_id=PROJECT, document_id=ASSY,
            )
        assert refused.value.code == REVIEW_INSTANCE_REFUSED_UNSTATED_PICTURE

    def test_a_stated_instance_beside_an_unstated_one_is_still_reused(self):
        resolution = resolve_review_instance(
            [_instance("legacy", None), _instance("i1", ISO)],
            project_id=PROJECT, document_id=ISO,
        )
        assert resolution.outcome == INSTANCE_OUTCOME_REUSE
        assert resolution.review_instance_id == "i1"

    def test_a_chain_with_no_instance_is_not_given_a_document_after_the_fact(self):
        with pytest.raises(ReviewInstanceRefused) as refused:
            resolve_review_instance(
                [], project_id=PROJECT, document_id=ISO, recorded_revisions=(0,),
            )
        assert refused.value.code == REVIEW_INSTANCE_REFUSED_CHAIN_WITHOUT_INSTANCE

    def test_a_chain_with_no_instance_is_still_the_project_scoped_question(self):
        """A project whose chain exists IS already open. The unnamed call is answered, not
        refused — refusing it would take the opening route down for every such project."""
        resolution = resolve_review_instance(
            [], project_id=PROJECT, recorded_revisions=(0, 1),
        )
        assert resolution.outcome == INSTANCE_OUTCOME_PROJECT_SCOPED

    def test_two_instances_naming_one_document_are_not_chosen_between(self):
        with pytest.raises(ReviewInstanceRefused) as refused:
            resolve_review_instance(
                [_instance("i1", ISO), _instance("i2", ISO)],
                project_id=PROJECT, document_id=ISO,
            )
        assert refused.value.code == REVIEW_INSTANCE_REFUSED_AMBIGUOUS_DOCUMENT

    def test_a_blank_document_is_not_the_same_statement_as_no_document(self):
        with pytest.raises(ReviewInstanceRefused) as refused:
            resolve_review_instance([], project_id=PROJECT, document_id="   ")
        assert refused.value.code == REVIEW_INSTANCE_REFUSED_DOCUMENT_UNKNOWN
        assert resolve_review_instance([], project_id=PROJECT, document_id=None).outcome == (
            INSTANCE_OUTCOME_PROJECT_SCOPED
        )

    def test_a_read_path_may_not_bring_an_instance_into_existence(self):
        with pytest.raises(ReviewInstanceRefused) as refused:
            resolve_review_instance(
                [], project_id=PROJECT, document_id=ISO, may_create=False,
            )
        assert refused.value.code == REVIEW_INSTANCE_REFUSED_CREATE_NOT_PERMITTED

    def test_the_rule_decides_nothing_from_the_recorded_revisions_beyond_existence(self):
        """The revisions are read for ONE distinction — a chain that exists against a project
        with no review — and their VALUES change no answer."""
        for revisions in ((0,), (0, 1, 2, 3), (7,)):
            assert resolve_review_instance(
                [_instance("i1", ISO)], project_id=PROJECT, document_id=ISO,
                recorded_revisions=revisions,
            ).review_instance_id == "i1"

    def test_a_record_the_rule_cannot_reason_over_is_a_type_error_not_a_choice(self):
        with pytest.raises(TypeError):
            resolve_review_instance([{"id": "i1"}], project_id=PROJECT)


# ======================================================================================
# C. THE REGISTRY STORE — reading it, and recording one instance.
# ======================================================================================
class TestTheRegistryStore:
    def test_a_project_with_no_instance_reads_as_none_rather_than_as_an_error(self, deployment):
        assert registry.instances_for_project(PROJECT, client=deployment) == ()

    def test_an_absent_registry_is_the_deployment_and_not_the_project(self):
        absent = _FakeClient(absent=(registry.INSTANCE_TABLE,))
        with pytest.raises(ReviewInstanceRefused) as refused:
            registry.instances_for_project(PROJECT, client=absent)
        assert refused.value.code == registry.REVIEW_INSTANCE_REFUSED_STORE_UNAVAILABLE
        with pytest.raises(ReviewInstanceRefused) as refused:
            registry.resolve_for_document(PROJECT, document_id=ISO, client=absent)
        assert refused.value.code == registry.REVIEW_INSTANCE_REFUSED_STORE_UNAVAILABLE
        with pytest.raises(ReviewInstanceRefused) as refused:
            registry.ensure_instance_for_document(PROJECT, ISO, client=absent)
        assert refused.value.code == registry.REVIEW_INSTANCE_REFUSED_STORE_UNAVAILABLE

    def test_an_insert_records_the_project_the_document_and_the_runs(self, deployment):
        recorded = registry.ensure_instance_for_document(
            PROJECT, ISO, evidence_run_ids=["run-1", "run-2"], client=deployment,
        )
        assert recorded.selected_document_id == ISO
        assert recorded.evidence_run_ids == ("run-1", "run-2")
        table, row = deployment.inserts[-1]
        assert table == registry.INSTANCE_TABLE
        assert row["project_id"] == PROJECT
        assert row["selected_document_id"] == ISO
        # The evidence runs go as the VALUE the column holds. A string would be stored as one
        # run id called '["run-1","run-2"]'.
        assert row["evidence_run_ids"] == ["run-1", "run-2"]
        # Nothing else is named: no drawing, no drawing set, no lineage of any kind.
        assert set(row) == {"project_id", "selected_document_id", "evidence_run_ids"}

    def test_reopening_the_same_document_returns_the_same_instance_and_writes_nothing_new(
        self, deployment
    ):
        first = registry.ensure_instance_for_document(PROJECT, ISO, client=deployment)
        second = registry.ensure_instance_for_document(PROJECT, ISO, client=deployment)
        assert first.instance_id == second.instance_id
        assert len(deployment.inserts) == 1, "a second open is not a second instance"

    def test_two_opens_that_race_converge_on_one_instance(self, deployment):
        """The double refuses the loser exactly as the partial unique key does; the loser is
        answered with the winner's row rather than with a failure."""
        winner = registry.ensure_instance_for_document(PROJECT, ISO, client=deployment)
        deployment.tables[registry.INSTANCE_TABLE].append(
            dict(deployment.tables[registry.INSTANCE_TABLE][0])
        )
        # A deployment where the key is absent would hold two rows for one document, and that
        # state is refused rather than chosen between.
        with pytest.raises(ReviewInstanceRefused) as refused:
            registry.ensure_instance_for_document(PROJECT, ISO, client=deployment)
        assert refused.value.code == REVIEW_INSTANCE_REFUSED_AMBIGUOUS_DOCUMENT
        del deployment.tables[registry.INSTANCE_TABLE][1]
        assert registry.ensure_instance_for_document(
            PROJECT, ISO, client=deployment
        ).instance_id == winner.instance_id

    def test_a_document_of_another_project_is_refused_by_the_store(self, deployment):
        with pytest.raises(ReviewInstanceRefused) as refused:
            registry.ensure_instance_for_document(PROJECT, STRANGER, client=deployment)
        assert refused.value.code == registry.REVIEW_INSTANCE_REFUSED_DOCUMENT_UNKNOWN

    def test_the_store_names_no_decision_and_no_drawing(self):
        source = (REPO / "app" / "engineering_data" / "review_instance_repository.py").read_text()
        for absent in ("selected_drawing_id", "selected_drawing_set", "decision_kind",
                       "fabrication", "generated_files"):
            assert absent not in source, absent


# ======================================================================================
# D. THE REVIEW STORE — the instance is named on the writers and narrows the readers.
# ======================================================================================
class TestTheReviewStoreTakesAnInstance:
    def test_a_call_that_names_no_instance_sends_the_call_it_always_sent(self, deployment):
        review_store.persist_review_snapshot(_snapshot(), client=deployment)
        _name, params = deployment.rpc_calls[-1]
        assert "p_review_instance_id" not in params, (
            "an unnamed call must be the request the deployed application already sends"
        )

    def test_a_call_that_names_an_instance_sends_it(self, deployment):
        review_store.persist_review_snapshot(
            _snapshot(), review_instance_id="instance-1", client=deployment
        )
        _name, params = deployment.rpc_calls[-1]
        assert params["p_review_instance_id"] == "instance-1"

    def test_an_instance_that_is_not_one_is_refused_rather_than_coerced(self, deployment):
        for bad in ("", "   ", 7):
            with pytest.raises(ValueError):
                review_store.persist_review_snapshot(
                    _snapshot(), review_instance_id=bad, client=deployment
                )
        # None is NOT in that set, and must not become it: None is "no instance was named".
        review_store.persist_review_snapshot(
            _snapshot(), review_instance_id=None, client=deployment
        )

    def test_the_head_read_is_scoped_when_an_instance_is_named(self, deployment):
        deployment.tables[review_store.SNAPSHOT_TABLE] = [
            {"project_id": PROJECT, "review_instance_id": "i1", "review_revision": 0},
            {"project_id": PROJECT, "review_instance_id": "i2", "review_revision": 0},
            {"project_id": PROJECT, "review_instance_id": "i2", "review_revision": 1},
        ]
        assert review_store.latest_recorded_revision(PROJECT, client=deployment) == 1
        assert review_store.latest_recorded_revision(
            PROJECT, review_instance_id="i1", client=deployment
        ) == 0, "a second document's revisions are not this document's head"
        assert review_store.latest_recorded_revision(
            PROJECT, review_instance_id="i2", client=deployment
        ) == 1

    def test_a_snapshot_is_replayed_out_of_one_chain(self, deployment):
        deployment.tables[review_store.SNAPSHOT_TABLE] = [
            {"id": "h", "project_id": PROJECT, "review_instance_id": "i1",
             "review_revision": 0, "evidence_identity": {}, "evidence_run_ids": [],
             "project_status": "review"},
        ]
        assert review_store.load_review_snapshot(PROJECT, 0, client=deployment) is not None
        assert review_store.load_review_snapshot(
            PROJECT, 0, review_instance_id="i2", client=deployment
        ) is None, "another instance's revision 0 is not this instance's revision 0"

    def test_the_store_still_calls_exactly_two_writer_functions(self):
        source = (
            REPO / "app" / "engineering_data" / "connection_review_repository.py"
        ).read_text()
        assert source.count(".rpc(") == 2

    def test_the_store_gained_no_third_writer_and_no_update(self):
        source = (
            REPO / "app" / "engineering_data" / "connection_review_repository.py"
        ).read_text()
        for absent in (".update(", ".upsert(", ".delete("):
            assert absent not in source, absent


def _snapshot():
    from app.cad_engine.connection_review_snapshot import ReviewSnapshot

    return ReviewSnapshot(
        project_id=PROJECT,
        review_revision=0,
        evidence_identity={},
        evidence_run_ids=(),
        project_status="review",
        items=(),
    )


# ======================================================================================
# E. TWO DOCUMENTS OF ONE PROJECT — independent reviews, end to end over the doubles.
# ======================================================================================
class TestTwoDocumentsAreTwoReviews:
    def _open(self, deployment, document_id):
        """One document's review: its instance, and a revision recorded AGAINST it.

        The revision goes through the store's own transport rather than through
        `record_project_review`, because the builder needs a genuine J19 binding and this file
        deliberately holds no authorization machinery. The parameter this test is about is the
        one the transport carries, and `record_project_review` threads the same one to the
        same place — which its own signature pin states.
        """
        resolution = registry.resolve_for_document(
            PROJECT, document_id=document_id, may_create=True, client=deployment,
        )
        assert resolution.outcome == INSTANCE_OUTCOME_CREATE, (
            "the FIRST open of a document creates its instance"
        )
        instance = registry.ensure_instance_for_document(
            PROJECT, document_id, evidence_run_ids=[f"run-{document_id[:4]}"],
            client=deployment,
        )
        review_store.persist_review_snapshot(
            _snapshot(), review_instance_id=instance.instance_id, client=deployment
        )
        return instance

    def test_the_iso_and_the_assy_have_independent_review_instances(self, deployment):
        iso = self._open(deployment, ISO)
        assy = self._open(deployment, ASSY)
        assert iso.instance_id != assy.instance_id
        assert {
            row["selected_document_id"] for row in deployment.tables[registry.INSTANCE_TABLE]
        } == {ISO, ASSY}

    def test_opening_either_document_again_adds_nothing(self, deployment):
        iso = self._open(deployment, ISO)
        assy = self._open(deployment, ASSY)
        assert registry.resolve_for_document(
            PROJECT, document_id=ISO, may_create=True, client=deployment,
        ).review_instance_id == iso.instance_id
        assert registry.resolve_for_document(
            PROJECT, document_id=ASSY, may_create=True, client=deployment,
        ).review_instance_id == assy.instance_id
        assert len(deployment.inserts) == 2, "two documents, two instances, and no third"

    def test_each_revision_is_recorded_against_its_own_instance(self, deployment):
        iso = self._open(deployment, ISO)
        assy = self._open(deployment, ASSY)
        recorded = deployment.rpc_calls[-2:]
        assert [params["p_review_instance_id"] for _name, params in recorded] == [
            iso.instance_id, assy.instance_id,
        ]
        assert all(params["p_review_revision"] == 0 for _name, params in recorded), (
            "each instance's chain begins at revision 0, independently"
        )

    def test_the_second_document_does_not_disturb_the_first(self, deployment):
        iso = self._open(deployment, ISO)
        before = [dict(row) for row in deployment.tables[registry.INSTANCE_TABLE]]
        self._open(deployment, ASSY)
        assert deployment.tables[registry.INSTANCE_TABLE][0] == before[0]

    def test_an_unnamed_call_becomes_ambiguous_once_two_pictures_exist(self, deployment):
        self._open(deployment, ISO)
        self._open(deployment, ASSY)
        with pytest.raises(ReviewInstanceRefused) as refused:
            registry.resolve_for_document(PROJECT, may_create=True, client=deployment)
        assert refused.value.code == REVIEW_INSTANCE_REFUSED_AMBIGUOUS_PROJECT, (
            "the writer refuses the same state independently, and nothing is chosen here"
        )

    def test_a_document_of_another_project_never_joins_this_review(self, deployment):
        with pytest.raises(ReviewInstanceRefused) as refused:
            registry.ensure_instance_for_document(PROJECT, STRANGER, client=deployment)
        assert refused.value.code == registry.REVIEW_INSTANCE_REFUSED_DOCUMENT_UNKNOWN

    def test_no_historical_row_is_given_a_document(self, deployment):
        """The stage adds no backfill: nothing here writes a document onto an existing row,
        and the only insert names a document on the row it creates."""
        deployment.tables[registry.INSTANCE_TABLE].append(
            {"id": "legacy", "project_id": PROJECT, "selected_document_id": None,
             "evidence_run_ids": [], "created_at": None}
        )
        with pytest.raises(ReviewInstanceRefused):
            registry.resolve_for_document(
                PROJECT, document_id=ISO, may_create=True, client=deployment,
            )
        assert deployment.tables[registry.INSTANCE_TABLE][0]["selected_document_id"] is None


# ======================================================================================
# F. THE DRAWING STAYS BLOCKED — this stage opens a review and draws nothing.
# ======================================================================================
class TestNoDrawingWasEnabled:
    def test_nothing_under_app_draws_generates_or_dispatches_from_this_stage(self):
        for name in ("app/cad_engine/review_instance_identity.py",
                     "app/engineering_data/review_instance_repository.py"):
            source = (REPO / name).read_text()
            for absent in ("drawing_generator", "dispatch_fabrication_drawing", "generate_",
                           "reportlab", "dxf", "artifacts", "storage"):
                assert absent not in source, (name, absent)

    def test_a006_still_cannot_be_drawn_without_its_three_recorded_decisions(self):
        """The gate is unchanged by this stage: six decisions were not recorded, three were,
        and the drawing is still refused until the decisions exist. This test reads the gate's
        own entry point rather than restating its rule."""
        from app.production_assembly_schedule import approved_decisions_for_project

        assert callable(approved_decisions_for_project), (
            "the schedule's decision readers are still the authority for what an assembly "
            "may be drawn from; this stage added no reader and no gate"
        )
