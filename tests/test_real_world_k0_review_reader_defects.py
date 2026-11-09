"""
K0 — two review-reader defects, fixed and proved.

WHAT THIS FILE IS

The proof for the two source corrections K0 makes before any review-INSTANCE work begins.
Neither correction is a feature: each removes a way the review reader misreports what is
persisted, and each is stated here against material the rest of the suite already treats as
genuine.

DEFECT 1 — a chain of exactly revision 0 read as no chain at all.

`_read_history` read `range(1, head + 1)`, so a project whose only recorded revision is 0
returned an empty chain. That is the state EVERY live review chain is in (four snapshot
rows, all at revision 0, one per project), and it is not the same state as "nothing
recorded" — which the persistence layer reports as `latest_recorded_revision` returning
None. The two were collapsed into one empty tuple.

J47 had already found and documented the underlying contradiction ("the chain J22's writer
requires is the chain J46's reader refuses") and refused to resolve it from the route side.
K0 resolves it on the reader's side by separating the RECORDED chain from the REPLAYED one:
revision 0 is read and reported, and is never replayed, because revision 0 IS the
reconstruction. `validate_history` — which owns the "contiguous from 1" vocabulary — is not
touched, and still refuses revision 0.

DEFECT 2 — a repository UUID lookup made with no UUID to look up.

The reconstruction read the document's selected lineage unconditionally, so a caller that
named no document caused the production store to filter on `id = None`. That is not an
empty answer: it is a malformed-input fault (PostgREST 22P02, `invalid input syntax for type
uuid: "None"`), and it surfaced in place of the refusal the path is supposed to make. The
read is now made only when there is a document to make it for, which is what `None` always
meant: no selection consulted, because no document was named.

WHAT IS REAL HERE, AND WHAT IS A DOUBLE

    REAL      J24A's producer over the genuine Arkles capture (30 real pages, 6 of them
              unparsable), J22's snapshot builder and row decoder, J46's own ledger of
              recorded revisions, the whole resumption module and the whole reconstruction
              module.
    DOUBLED   the persistence layer `_read_history` reads through, and the project store.
              Both record what was asked of them, and both can FAIL: the persistence double
              is driven at head None, head 0 and head 1, and the store double raises the
              transport's own fault if it is ever handed a non-UUID id. A double that could
              only be well-formed could not evidence either correction.

WHAT THIS FILE DOES NOT CLAIM

It writes nothing, calls no AI, generates nothing and resolves nothing. The persistence
double has no write method to call, and one test below asserts that the two changed
functions name no write verb at all — so "no database writes occur" is a property of the
code under test and not merely of the double.
"""
from __future__ import annotations

import importlib
import inspect

import pytest

from app.cad_engine.connection_review_snapshot import (
    SNAPSHOT_REFUSED_ARTIFACT_REFERENCE,
    SNAPSHOT_REFUSED_DUPLICATE_PACKAGE_ID,
    SNAPSHOT_REFUSED_INSTANCE_AMBIGUOUS,
    SNAPSHOT_REFUSED_NO_REVIEW_LAYER,
    SNAPSHOT_REFUSED_PRIOR_REVISION_DIVERGED,
    SNAPSHOT_REFUSED_PROJECT_MISMATCH,
    SNAPSHOT_REFUSED_PROJECT_UNKNOWN,
    SNAPSHOT_REFUSED_REVISION_GAP,
    SNAPSHOT_REFUSED_UNREPRESENTABLE,
    build_review_snapshot,
)
from app.production_review import project_workflow_reconstruction as producer
from app.production_review import project_workflow_resumption as resumption

from tests import test_real_world_j23_page_extraction_capture as j23
from tests import test_real_world_j24a_revision_zero_producer as j24a
from tests.test_real_world_j46_project_workflow_resumption import _Ledger

REPO = j24a.REPO

#: A source id that is never a UUID, used only where a document_id must be well formed.
DOC_A = "00000000-0000-4000-8000-00000000d0c1"

#: The write verbs neither corrected function may name. `resume_project_workflow` and
#: `_read_history` read; a write reached from either would be a write the K0 change
#: introduced.
_WRITE_VERBS = (
    "insert", "update", "upsert", "delete", "truncate", "rpc(",
    "record_project_review", "persist_review_snapshot", "persist_connection_review",
)


# ======================================================================================
# The persistence layer, as a double that records its reads and can hold any head.
# ======================================================================================
class _PersistenceLayer:
    """`_read_history`'s two reads, plus a record of every call made to them.

    It has NO write method, deliberately: the production layer's writers are
    `record_connection_review_snapshot` and `record_connection_review_citations`, reached
    through `record_project_review` / `persist_review_snapshot`, and none of them exists
    here — so a write from this path is a call to a method that is not there rather than a
    call a permissive double would have absorbed.
    """

    def __init__(self, *, head, snapshots=()):
        self._head = head
        self._snapshots = dict(snapshots)
        self.reads: list[tuple[str, object]] = []

    def latest_recorded_revision(self, project_id, *, client=None):
        self.reads.append(("latest_recorded_revision", project_id))
        return self._head

    def load_review_snapshot(self, project_id, review_revision, *, client=None):
        self.reads.append(("load_review_snapshot", review_revision))
        return self._snapshots.get(review_revision)


@pytest.fixture()
def persistence(monkeypatch):
    """Installs a persistence double for the life of one test.

    `_read_history` imports the persistence layer INSIDE itself (`from app.engineering_data
    import connection_review_repository as review_store`), so the attribute lookup happens
    at call time and patching the module's attributes is what the function actually sees.
    """

    module = importlib.import_module("app.engineering_data.connection_review_repository")

    def _install(*, head, snapshots=()):
        layer = _PersistenceLayer(head=head, snapshots=snapshots)
        monkeypatch.setattr(module, "latest_recorded_revision", layer.latest_recorded_revision)
        monkeypatch.setattr(module, "load_review_snapshot", layer.load_review_snapshot)
        return layer

    return _install


@pytest.fixture(scope="module")
def arkles():
    """The genuine revision-0 reconstruction, and the store it was built from."""
    store = j24a._arkles_store()
    reconstruction = j24a._reconstruct(store, j24a.ARKLES_PROJECT)
    assert reconstruction is not None
    return store, reconstruction


@pytest.fixture(scope="module")
def revision_zero(arkles):
    """J22's own snapshot of the genuine Arkles revision 0 — the row `POST /open` writes."""
    return build_review_snapshot(
        arkles[1].workflow,
        project_id=j24a.ARKLES_PROJECT,
        evidence_rows={"steel_members": [], "connections": []},
    )


def _resume(store, *, history, **kwargs):
    return resumption.resume_project_workflow(
        j24a.ARKLES_PROJECT,
        section_matcher=j24a._StubMatcher(),
        repository=store,
        history=history,
        **kwargs,
    )


# ======================================================================================
# DEFECT 1 — the recorded chain and the replayed chain are not the same chain.
# ======================================================================================
class TestARevisionZeroIsARecordedRevision:
    def test_a_chain_of_exactly_revision_zero_is_read_as_a_chain(self, persistence, revision_zero):
        """THE REGRESSION. `head == 0` used to return `()` — the same answer as no chain."""
        layer = persistence(head=0, snapshots={0: revision_zero})

        chain = resumption._read_history(j24a.ARKLES_PROJECT)

        assert [snapshot.review_revision for snapshot in chain] == [0]
        assert layer.reads == [
            ("latest_recorded_revision", j24a.ARKLES_PROJECT),
            ("load_review_snapshot", 0),
        ]

    def test_a_project_with_nothing_recorded_reads_no_revision(self, persistence):
        """The other state, and the one that IS an empty history."""
        layer = persistence(head=None)

        assert resumption._read_history(j24a.ARKLES_PROJECT) == ()
        assert layer.reads == [("latest_recorded_revision", j24a.ARKLES_PROJECT)]

    def test_the_two_states_are_no_longer_the_same_answer(self, persistence, revision_zero):
        """The whole of the defect, stated as the difference between the two answers.

        `latest_recorded_revision` answering None and answering 0 are two different facts
        about a project, and the reader must return two different things for them. Before
        K0 it returned `()` for both.
        """
        # Each layer is installed immediately before the read it answers, because the
        # fixture patches the module's own attributes and the last install is the one the
        # function sees.
        nothing = persistence(head=None)
        empty = resumption._read_history(j24a.ARKLES_PROJECT)

        recorded_zero = persistence(head=0, snapshots={0: revision_zero})
        recorded = resumption._read_history(j24a.ARKLES_PROJECT)

        assert empty == ()
        assert [snapshot.review_revision for snapshot in recorded] == [0]
        assert empty != recorded, "revision 0 recorded still reads as no chain at all"
        assert nothing.reads == [("latest_recorded_revision", j24a.ARKLES_PROJECT)]
        assert recorded_zero.reads[-1] == ("load_review_snapshot", 0)

    def test_head_revision_zero_is_not_a_missing_history(self, persistence, revision_zero, arkles):
        """No refusal: a chain of exactly (0,) resumes, and says so."""
        persistence(head=0, snapshots={0: revision_zero})
        store, reconstruction = arkles

        result = _resume(store, history=None)

        assert result is not None
        assert result.head_revision == 0
        assert result.revisions == (0,)
        assert result.agreements == ()
        assert result.workflow == reconstruction.workflow

    def test_a_recorded_revision_zero_is_never_replayed(self, persistence, revision_zero, arkles, monkeypatch):
        """It is reported, and it is not replayed onto the reconstruction that IS revision 0."""
        persistence(head=0, snapshots={0: revision_zero})
        store, _ = arkles
        replayed = []
        real = resumption.replay_revision
        monkeypatch.setattr(
            resumption, "replay_revision",
            lambda workflow, *, snapshot: replayed.append(snapshot.review_revision) or real(
                workflow, snapshot=snapshot),
        )

        result = _resume(store, history=None)

        assert replayed == []
        assert result.revisions == (0,)

    def test_revision_zero_and_revision_one_are_read_and_only_one_is_replayed(
        self, persistence, revision_zero, arkles, monkeypatch
    ):
        """The split, end to end, over J46's own genuine recorded revision.

        The recorded revision 1 moves RP-0001 to AUTO/GENERATED/VERIFIED — a state the
        revision-0 reconstruction cannot produce, because revision 0 says REVIEW for all
        three connections. So the state below can only have come from the recorded row,
        which is what makes this a replay and not a recomputation.
        """
        ledger = _Ledger(arkles[1].workflow)
        ledger.advance("RP-0001", decision="AUTO", output_status="GENERATED",
                       verification_status="VERIFIED",
                       generated_files=("artifacts/RP-0001.pdf",))
        revision_one = ledger.snapshots[0]
        persistence(head=1, snapshots={0: revision_zero, 1: revision_one})
        store, _ = arkles
        replayed = []
        real = resumption.replay_revision
        monkeypatch.setattr(
            resumption, "replay_revision",
            lambda workflow, *, snapshot: replayed.append(snapshot.review_revision) or real(
                workflow, snapshot=snapshot),
        )

        result = _resume(store, history=None)

        assert replayed == [1], "revision 0 was replayed, or revision 1 was not"
        assert result.head_revision == 1
        assert result.revisions == (0, 1)
        assert result.workflow.revision == 1
        state = next(c for c in result.workflow.connections if c.package_id == "RP-0001")
        assert state.decision == "AUTO"
        assert state.output_status == "GENERATED"
        assert state.verification_status == "VERIFIED"

    def test_a_revision_one_only_chain_still_reports_exactly_what_it_reported_before(
        self, arkles
    ):
        """The INJECTED-history path, unchanged: a chain without revision 0 is untouched.

        `history` is the persisted chain, so it can now legitimately carry revision 0; a
        caller that hands over revisions 1..N, as every existing caller and test does,
        gets back exactly the chain it handed over.
        """
        store, reconstruction = arkles
        ledger = _Ledger(reconstruction.workflow)
        ledger.advance("RP-0001", decision="AUTO", output_status="GENERATED",
                       verification_status="VERIFIED")

        result = _resume(store, history=ledger.snapshots)

        assert result.revisions == (1,)
        assert result.head_revision == 1
        assert result.workflow.revision == 1

    def test_a_boolean_false_revision_is_refused_rather_than_read_as_revision_zero(self, arkles):
        """`False == 0` in Python, so the filter holds back a REAL integer zero only.

        A `!= 0` test would have swallowed this snapshot silently — the same class of hole a
        `>= 1` test opens for a negative revision — and the chain would then have been
        reported as a clean chain of revisions that were never there.
        """
        store, reconstruction = arkles
        chain = _Ledger(reconstruction.workflow)
        chain.advance("RP-0001")
        header, items = chain.page(1)
        header["review_revision"] = False
        chain.rows[-1] = (header, items)

        with pytest.raises(resumption.ResumptionRefused) as caught:
            _resume(store, history=chain.snapshots)
        assert caught.value.code == resumption.RESUMPTION_HISTORY_GAP

    def test_a_revision_below_zero_is_still_refused_rather_than_filtered_away(self, arkles):
        """Only revision 0 is held back from the replay chain — nothing else is hidden.

        A `>= 1` filter would have dropped a negative revision silently. Exactly revision 0
        is excluded, and everything else reaches the rule that owns that vocabulary.
        """
        store, reconstruction = arkles
        chain = _Ledger(reconstruction.workflow)
        chain.advance("RP-0001")
        header, items = chain.page(1)
        header["review_revision"] = -1
        chain.rows[-1] = (header, items)

        with pytest.raises(resumption.ResumptionRefused) as caught:
            _resume(store, history=chain.snapshots)
        assert caught.value.code == resumption.RESUMPTION_HISTORY_GAP


# ======================================================================================
# DEFECT 2 — the selection read needs a document to be made for.
# ======================================================================================
class _UuidFault(Exception):
    """What the transport answers when a UUID column is filtered on `None`.

    The production error is PostgREST 22P02, `invalid input syntax for type uuid: "None"`.
    Reproduced as its own exception so a test can prove the read is never made that way,
    and can also prove the trap fires when it is.
    """


def _trap(store):
    """The store's selection read, replaced by one that records its argument and refuses None."""
    selection_reads = []

    def selected_drawing_id_for_document(document_id):
        store.calls.append(("selected_drawing_id_for_document", document_id))
        selection_reads.append(document_id)
        if not isinstance(document_id, str) or not document_id.strip():
            raise _UuidFault(
                f'invalid input syntax for type uuid: "{document_id}"'
            )
        return store._selected_drawing_id

    store.selected_drawing_id_for_document = selected_drawing_id_for_document
    store.selection_reads = selection_reads
    return store


def _two_lineage_store():
    """One project, two drawings, each with a persisted reading — the ambiguous shape."""
    table = j23._CaptureTable()
    j23._record(table, j24a._arkles_pages(), run="run-one",
                drawing=j24a.ARKLES_DRAWING, drawing_set=j24a.ARKLES_SET,
                project=j24a.ARKLES_PROJECT)
    j23._record(table, j24a._arkles_pages(), run="run-two",
                drawing="drawing-second", drawing_set="set-second",
                project=j24a.ARKLES_PROJECT)
    store = j24a._Persisted(
        drawing_sets=[
            j24a._drawing_set(j24a.ARKLES_PROJECT, j24a.ARKLES_SET,
                              page_count=j24a.ARKLES_PAGE_COUNT),
            j24a._drawing_set(j24a.ARKLES_PROJECT, "set-second",
                              page_count=j24a.ARKLES_PAGE_COUNT),
        ],
        drawings=[
            j24a._drawing(j24a.ARKLES_SET, j24a.ARKLES_DRAWING,
                          page_count=j24a.ARKLES_PAGE_COUNT),
            j24a._drawing("set-second", "drawing-second",
                          page_count=j24a.ARKLES_PAGE_COUNT),
        ],
        table=table,
        members=j24a._member_rows_for(j24a._arkles_pages()),
    )
    store.known_projects = (j24a.ARKLES_PROJECT,)
    return store


def _arkles_store_with_document(document_id, *, selected):
    """The genuine Arkles store, its drawing filed under a document, and a selection."""
    store = j24a._arkles_store()
    for drawing in store._drawings:
        drawing["document_id"] = document_id
    store._selected_drawing_id = selected
    return store


class TestBTheSelectionReadNeedsADocument:
    def test_the_trap_fires_when_it_is_handed_no_uuid(self):
        """The control. Without this, the silence below would prove nothing."""
        store = _trap(j24a._arkles_store())

        with pytest.raises(_UuidFault):
            store.selected_drawing_id_for_document(None)

    def test_a_reconstruction_without_a_document_id_makes_no_selection_read(self):
        """THE REGRESSION. This is the call that used to reach PostgREST as `id = None`."""
        store = _trap(j24a._arkles_store())

        result = j24a._reconstruct(store, j24a.ARKLES_PROJECT)

        assert result is not None
        assert store.selection_reads == [], (
            "the reconstruction looked a selection up with no document to look it up for"
        )

    def test_no_read_receives_none_as_a_uuid(self):
        """Every id handed to every read the reconstruction makes is a real id."""
        store = _trap(j24a._arkles_store())

        j24a._reconstruct(store, j24a.ARKLES_PROJECT)

        for name, value in store.calls:
            assert value is not None, f"{name} was called with None"
            assert isinstance(value, str) and value.strip(), (name, value)

    def test_two_readable_lineages_without_a_document_id_are_refused_as_ambiguous(self):
        """The refusal the defect was displacing, and it is the ambiguity one."""
        store = _trap(_two_lineage_store())

        with pytest.raises(producer.ReconstructionRefused) as caught:
            j24a._reconstruct(store, j24a.ARKLES_PROJECT)

        assert caught.value.code == producer.RECONSTRUCTION_AMBIGUOUS_DOCUMENT
        assert store.selection_reads == []

    def test_a_single_lineage_without_a_document_id_still_reconstructs(self):
        """The ordinary path is not narrowed: one readable lineage needs no document named."""
        store = _trap(j24a._arkles_store())

        result = j24a._reconstruct(store, j24a.ARKLES_PROJECT)

        assert result is not None
        assert result.drawing_id == j24a.ARKLES_DRAWING
        assert result.workflow.revision == 0

    def test_a_named_document_still_reads_its_selection(self):
        """The explicit path is unchanged: named document in, its selection read, filter applied."""
        store = _trap(_arkles_store_with_document(DOC_A, selected=j24a.ARKLES_DRAWING))

        result = j24a._reconstruct(store, j24a.ARKLES_PROJECT, document_id=DOC_A)

        assert result is not None
        assert result.drawing_id == j24a.ARKLES_DRAWING
        assert store.selection_reads == [DOC_A]

    def test_a_selection_naming_a_drawing_the_document_lacks_is_still_refused(self):
        """L19's fail-closed rule survives: no fallback to another lineage."""
        store = _trap(_arkles_store_with_document(DOC_A, selected="a-drawing-that-is-not-here"))

        with pytest.raises(producer.ReconstructionRefused) as caught:
            j24a._reconstruct(store, j24a.ARKLES_PROJECT, document_id=DOC_A)

        assert caught.value.code == producer.RECONSTRUCTION_NO_CAPTURE

    def test_an_unselected_document_still_reconstructs_its_lineage(self):
        """`None` selection is the ordinary state, and reads as one."""
        store = _trap(_arkles_store_with_document(DOC_A, selected=None))

        result = j24a._reconstruct(store, j24a.ARKLES_PROJECT, document_id=DOC_A)

        assert result is not None
        assert store.selection_reads == [DOC_A]


# ======================================================================================
# C. WHAT MUST NOT HAVE MOVED.
# ======================================================================================
class TestCNothingElseMoved:
    def test_validate_history_still_refuses_revision_zero(self):
        """The vocabulary rule the reader no longer routes into — unchecked, and unmoved."""
        with pytest.raises(resumption.ResumptionRefused) as caught:
            resumption.validate_history([0])
        assert caught.value.code == resumption.RESUMPTION_HISTORY_GAP

    def test_validate_history_still_refuses_every_other_malformed_chain(self):
        with pytest.raises(resumption.ResumptionRefused) as caught:
            resumption.validate_history([2])
        assert caught.value.code == resumption.RESUMPTION_HISTORY_GAP
        with pytest.raises(resumption.ResumptionRefused) as caught:
            resumption.validate_history([1, 1])
        assert caught.value.code == resumption.RESUMPTION_DUPLICATE_REVISION
        for malformed in (-1, True, "1", None):
            with pytest.raises(resumption.ResumptionRefused) as caught:
                resumption.validate_history([malformed])
            assert caught.value.code == resumption.RESUMPTION_HISTORY_GAP, malformed
        assert resumption.validate_history([]) == ()
        assert resumption.validate_history([1, 2, 3]) == (1, 2, 3)

    def test_the_j21_refusal_vocabulary_is_exactly_what_it_was(self):
        """K0 added no J21 refusal. A new one would appear here."""
        assert {
            SNAPSHOT_REFUSED_PROJECT_UNKNOWN,
            SNAPSHOT_REFUSED_PROJECT_MISMATCH,
            SNAPSHOT_REFUSED_NO_REVIEW_LAYER,
            SNAPSHOT_REFUSED_REVISION_GAP,
            SNAPSHOT_REFUSED_UNREPRESENTABLE,
            SNAPSHOT_REFUSED_DUPLICATE_PACKAGE_ID,
            SNAPSHOT_REFUSED_PRIOR_REVISION_DIVERGED,
            # M67H — the durable-reference pair rule and the fail-closed unnamed
            # multi-instance read. Both are deliberate additions; this pin records
            # them rather than letting the vocabulary grow silently.
            SNAPSHOT_REFUSED_ARTIFACT_REFERENCE,
            SNAPSHOT_REFUSED_INSTANCE_AMBIGUOUS,
        } == {
            value for name, value in vars(
                importlib.import_module("app.cad_engine.connection_review_snapshot")
            ).items() if name.startswith("SNAPSHOT_REFUSED_")
        }

    def test_the_j21_builder_still_refuses_a_workflow_the_chain_does_not_follow(self, arkles):
        """One of J21's own guards, exercised rather than read.

        The genuine revision-0 reconstruction offered against a chain that has already
        reached revision 1: J21 refuses to record it, because recording it would leave a
        gap and renumbering it would be a second revision system.
        """
        from app.cad_engine.connection_review_snapshot import SnapshotRefused

        with pytest.raises(SnapshotRefused) as caught:
            build_review_snapshot(
                arkles[1].workflow,
                project_id=j24a.ARKLES_PROJECT,
                evidence_rows={"steel_members": [], "connections": []},
                previous_revision=1,
            )
        assert caught.value.code == SNAPSHOT_REFUSED_REVISION_GAP

    def test_neither_corrected_function_names_a_write_verb(self):
        """`no database writes occur` is a property of the code, not of the double."""
        for function in (resumption._read_history, resumption.resume_project_workflow,
                         producer.reconstruct_project_workflow):
            source = inspect.getsource(function)
            for verb in _WRITE_VERBS:
                assert verb not in source, f"{function.__name__} names {verb!r}"

    def test_the_resumption_module_still_binds_its_reads_inside_the_functions(self):
        """The persistence layer is still imported where it is read, never at module level."""
        source = inspect.getsource(resumption)
        for line in source.splitlines():
            if line.startswith("from app.engineering_data") or line.startswith(
                "import app.engineering_data"
            ):
                pytest.fail(f"the persistence layer is imported at module level: {line!r}")
