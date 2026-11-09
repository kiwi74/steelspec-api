"""M67H1 — TWO REVIEW INSTANCES CAN OWN DISTINCT REVIEW ROWS AND REFERENCES.

WHAT THIS FILE PROVES
=====================
M67H stored a durable artifact reference on `connection_review_items`, but the LIVE
primary keys are project-scoped. A second review instance at the same project,
revision and package ID collided at the SNAPSHOT header first and at the item second,
so its reference could never be written.

This module drives the REAL `persist_review_snapshot` against a PostgREST double that
models those keys:

  * under the LIVE keys the second instance is refused;
  * under a snapshot-only instance key it is still refused (the item key collides);
  * only when BOTH keys are instance-qualified do both instances persist;
  * each persisted pair is then read back for its exact instance with the REAL
    `load_review_snapshot`, and the unnamed read fails closed.

WHAT IT DOES NOT PROVE
======================
The double is not PostgreSQL. DDL acceptance, FK enforcement, CHECK enforcement,
transaction rollback, append-only triggers, RLS, grants and PostgREST transport remain
UNVERIFIED until the authored migrations are applied to a disposable database. This file
proves the APPLICATION side of the contract and the exact key requirement the migration
must satisfy.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
from pathlib import Path

os.environ.setdefault("SUPABASE_URL", "https://m67h1-keys.test.supabase.co")
os.environ.setdefault(
    "SUPABASE_SERVICE_ROLE_KEY", "m67h1-keys-placeholder-not-a-credential")

import pytest  # noqa: E402

import app.engineering_data.connection_review_repository as store  # noqa: E402
from app.cad_engine.connection_review_snapshot import (  # noqa: E402
    ReviewSnapshot,
    SnapshotRefused,
    build_review_snapshot,
    snapshot_from_rows,
)
from tests.test_real_world_m67f_production_route_package import (  # noqa: E402
    OWNER,
    PROJECT,
    _fresh_workflow,
)

INSTANCE_A = "11111111-1111-4111-8111-111111111111"
INSTANCE_B = "22222222-2222-4222-8222-222222222222"
HASH_A = hashlib.sha256(b"artifact-a").hexdigest()
HASH_B = hashlib.sha256(b"artifact-b").hexdigest()
PATH_A = f"{OWNER}/{PROJECT}/package-r0-i{INSTANCE_A}-RP-0001/fabrication.pdf"
PATH_B = f"{OWNER}/{PROJECT}/package-r0-i{INSTANCE_B}-RP-0001/fabrication.pdf"
REPO = Path(__file__).resolve().parents[1]

M67H = "20261024000000_m67h_durable_artifact_reference.sql"
M67H1 = "20261024010000_m67h1_instance_scoped_review_keys.sql"


class _KeyRefused(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


class _Result:
    def __init__(self, data):
        self.data = data


class _Query:
    def __init__(self, rows):
        self.rows = rows
        self.filters = []

    def select(self, _columns):
        return self

    def eq(self, column, value):
        self.filters.append((column, value))
        return self

    def execute(self):
        return _Result([
            row for row in self.rows
            if all(row.get(column) == value for column, value in self.filters)
        ])


class _Rpc:
    def __init__(self, store_, params):
        self.store = store_
        self.params = params

    def execute(self):
        return self.store.write(self.params)


class _LiveKeyStore:
    """A PostgREST double that enforces the key set the migration is being proven against.

    `mode` selects which key set the double enforces:
      * "live"           — the project-scoped keys currently live;
      * "snapshot_scoped"— header instance-scoped, item still project-scoped;
      * "scoped"         — both instance-qualified, as M67H1 authors them.
    """

    def __init__(self, mode="scoped"):
        self.mode = mode
        self.snapshots = []
        self.items = []
        self.instances = {}  # project_id -> set(instance_id)
        self.calls = []

    # -- the writer -----------------------------------------------------------------
    def rpc(self, function, params):
        assert function == store.WRITER_FUNCTION, function
        self.calls.append(params)
        return _Rpc(self, params)

    def _resolve_instance(self, project, revision, named):
        held = self.instances.setdefault(project, set())
        if named is not None:
            # The registry is authoritative; a named, known instance is used as itself.
            held.add(named)
            return named
        if len(held) == 1:
            return next(iter(held))
        if len(held) == 0 and revision == 0:
            instance = INSTANCE_A
            held.add(instance)
            return instance
        raise _KeyRefused(
            "P0001",
            "SNAPSHOT_REFUSED_INSTANCE_UNRESOLVED: no single instance is stated",
        )

    def write(self, params):
        project = params["p_project_id"]
        revision = params["p_review_revision"]
        instance = self._resolve_instance(
            project, revision, params.get("p_review_instance_id"))
        expected = max(
            (row["review_revision"] for row in self.snapshots
             if row["project_id"] == project
             and row["review_instance_id"] == instance),
            default=-1,
        ) + 1
        if revision != expected:
            raise _KeyRefused(
                "P0001",
                f"SNAPSHOT_REFUSED_REVISION_GAP: instance {instance} expects {expected}",
            )

        items = json.loads(params["p_items"])
        header_key = (
            (project, revision) if self.mode == "live" else (instance, revision)
        )
        if any(
            (row["project_id"], row["review_revision"]) == header_key
            if self.mode == "live"
            else (row["review_instance_id"], row["review_revision"]) == header_key
            for row in self.snapshots
        ):
            raise _KeyRefused(
                "23505",
                "duplicate key value violates unique constraint "
                "connection_review_snapshots_pkey",
            )

        for item in items:
            if (item.get("durable_artifact_path") is None) != (
                    item.get("durable_artifact_sha256") is None):
                raise _KeyRefused("23514", "durable artifact pair is half-stated")
            digest = item.get("durable_artifact_sha256")
            if digest is not None and not re.fullmatch(r"[0-9a-f]{64}", digest):
                raise _KeyRefused("23514", "durable artifact digest is malformed")
            item_key = (
                (project, revision, item["review_package_id"])
                if self.mode != "scoped"
                else (instance, revision, item["review_package_id"])
            )
            if any(
                (row["project_id"], row["review_revision"],
                 row["review_package_id"]) == item_key
                if self.mode != "scoped"
                else (row["review_instance_id"], row["review_revision"],
                      row["review_package_id"]) == item_key
                for row in self.items
            ):
                raise _KeyRefused(
                    "23505",
                    "duplicate key value violates unique constraint "
                    "connection_review_items_pkey",
                )

        # Atomic: nothing is appended until every check above passed.
        self.snapshots.append({
            "project_id": project,
            "review_revision": revision,
            "review_instance_id": instance,
            "project_status": params["p_project_status"],
            "evidence_identity": json.loads(params["p_evidence_identity"]),
            "evidence_run_ids": json.loads(params["p_evidence_run_ids"]),
        })
        for item in items:
            self.items.append({
                **item,
                "project_id": project,
                "review_revision": revision,
                "review_instance_id": instance,
            })
        return None

    # -- the readers ----------------------------------------------------------------
    def table(self, name):
        if name == store.SNAPSHOT_TABLE:
            return _Query(self.snapshots)
        if name == store.ITEM_TABLE:
            return _Query(self.items)
        if name == store.CITATION_TABLE:
            return _Query([])
        raise AssertionError(name)


# ======================================================================================
# 1. The decisive key test.
# ======================================================================================
def _snapshots(tmp_path):
    workflow, _group = _fresh_workflow(tmp_path)
    package_id = workflow.connections[0].package_id

    def build(instance, path, digest):
        return build_review_snapshot(
            workflow,
            project_id=PROJECT,
            evidence_rows={"steel_members": (), "connections": ()},
            durable_references={package_id: (path, digest)},
            review_instance_id=instance,
        )

    return build(INSTANCE_A, PATH_A, HASH_A), build(INSTANCE_B, PATH_B, HASH_B)


def test_the_live_keys_refuse_the_second_instance(tmp_path):
    live = _LiveKeyStore("live")
    snap_a, snap_b = _snapshots(tmp_path)
    store.persist_review_snapshot(
        snap_a, review_instance_id=INSTANCE_A, client=live)

    with pytest.raises(SnapshotRefused) as caught:
        store.persist_review_snapshot(
            snap_b, review_instance_id=INSTANCE_B, client=live)
    assert caught.value.code == store.SNAPSHOT_REFUSED_REVISION_GAP
    assert len(live.snapshots) == 1
    assert len(live.items) == 1


def test_a_snapshot_only_key_still_refuses_the_item_collision(tmp_path):
    partial = _LiveKeyStore("snapshot_scoped")
    snap_a, snap_b = _snapshots(tmp_path)
    store.persist_review_snapshot(
        snap_a, review_instance_id=INSTANCE_A, client=partial)

    with pytest.raises(SnapshotRefused) as caught:
        store.persist_review_snapshot(
            snap_b, review_instance_id=INSTANCE_B, client=partial)
    assert caught.value.code == store.SNAPSHOT_REFUSED_REVISION_GAP
    # The fake is atomic: the second header did not survive the item collision.
    assert len(partial.snapshots) == 1
    assert len(partial.items) == 1


def test_both_instance_qualified_keys_persist_and_read_back(tmp_path):
    scoped = _LiveKeyStore("scoped")
    snap_a, snap_b = _snapshots(tmp_path)
    store.persist_review_snapshot(
        snap_a, review_instance_id=INSTANCE_A, client=scoped)
    store.persist_review_snapshot(
        snap_b, review_instance_id=INSTANCE_B, client=scoped)

    assert len(scoped.snapshots) == 2
    assert len(scoped.items) == 2
    assert {(row["review_instance_id"], row["durable_artifact_path"])
            for row in scoped.items} == {
        (INSTANCE_A, PATH_A), (INSTANCE_B, PATH_B)}

    read_a = store.load_review_snapshot(
        PROJECT, 0, review_instance_id=INSTANCE_A, client=scoped)
    read_b = store.load_review_snapshot(
        PROJECT, 0, review_instance_id=INSTANCE_B, client=scoped)
    assert read_a.review_instance_id == INSTANCE_A
    assert read_b.review_instance_id == INSTANCE_B
    assert read_a.items[0].durable_artifact_path == PATH_A
    assert read_a.items[0].durable_artifact_sha256 == HASH_A
    assert read_b.items[0].durable_artifact_path == PATH_B
    assert read_b.items[0].durable_artifact_sha256 == HASH_B
    assert PATH_B not in json.dumps(read_a.to_rows())
    assert PATH_A not in json.dumps(read_b.to_rows())

    # An unnamed read must never choose or merge the two pictures.
    with pytest.raises(SnapshotRefused) as caught:
        store.load_review_snapshot(PROJECT, 0, client=scoped)
    assert caught.value.code == store.SNAPSHOT_REFUSED_INSTANCE_AMBIGUOUS


def test_the_readback_object_is_the_recorded_one_not_the_input(tmp_path):
    scoped = _LiveKeyStore("scoped")
    snap_a, _snap_b = _snapshots(tmp_path)
    store.persist_review_snapshot(
        snap_a, review_instance_id=INSTANCE_A, client=scoped)
    header = scoped.snapshots[0]
    rebuilt = snapshot_from_rows(header, scoped.items)
    assert rebuilt.items[0].durable_artifact_path == PATH_A
    assert rebuilt.review_instance_id == INSTANCE_A


# ======================================================================================
# 2. The citation reader applies the same fail-closed rule.
# ======================================================================================
class _CitationClient:
    def __init__(self, rows):
        self.rows = rows

    def table(self, _name):
        return _Query(self.rows)


def _citation_row(instance, field="location"):
    return {
        "project_id": PROJECT, "review_revision": 1,
        "review_package_id": "RP-0001", "field_name": field, "ordinal": 0,
        "citation_kind": "HUMAN_SUPPLIED", "document_id": None,
        "drawing_id": "D1", "page_number": 1, "analysis_run_id": "RUN-1",
        "annotation_x": None, "annotation_y": None,
        "extractor_version": "v1", "anchor": {},
        "review_instance_id": instance,
        "recorded_at": "2026-10-21T00:00:00Z",
    }


def test_unnamed_citation_read_refuses_to_merge_instances():
    client = _CitationClient([
        _citation_row(INSTANCE_A), _citation_row(INSTANCE_B, "material"),
    ])
    with pytest.raises(SnapshotRefused) as caught:
        store.load_review_citations(PROJECT, 1, client=client)
    assert caught.value.code == store.SNAPSHOT_REFUSED_INSTANCE_AMBIGUOUS

    only_a = store.load_review_citations(
        PROJECT, 1, review_instance_id=INSTANCE_A, client=client)
    assert len(only_a) == 1
    assert only_a[0].field_name == "location"


# ======================================================================================
# 3. The authored key migration.
# ======================================================================================
class TestTheInstanceKeyMigration:
    def _sql(self):
        return (REPO / "supabase" / "migrations" / M67H1).read_text()

    def test_it_sorts_after_m67h_and_supersedes_k1b(self):
        names = sorted(path.name for path in
                       (REPO / "supabase" / "migrations").glob("*.sql"))
        assert names.index(M67H) + 1 == names.index(M67H1)
        sql = self._sql()
        assert "K1B" in sql and "must NEVER run" in sql
        assert "K1C-1 -> M67H -> THIS FILE" in sql

    def test_it_moves_all_four_keys_and_nulls(self):
        sql = self._sql()
        assert "primary key (review_instance_id, review_revision)" in sql
        assert "primary key (review_instance_id, review_revision, review_package_id)" in sql
        assert (
            "primary key (review_instance_id, review_revision, review_package_id,\n"
            "                     field_name, ordinal)" in sql)
        assert sql.count("alter column review_instance_id set not null") == 4
        for name in (
            "connection_review_snapshots_pkey",
            "connection_review_items_pkey",
            "connection_review_item_citations_pkey",
            "welded_review_evidence_pkey",
        ):
            assert f"drop constraint {name}" in sql
            assert f"add constraint {name}" in sql

    def test_it_repoints_every_child_foreign_key_including_welded(self):
        sql = self._sql()
        for name in (
            "connection_review_items_snapshot_fkey",
            "connection_review_item_citations_item_fkey",
            "welded_review_evidence_item_fkey",
            "welded_review_evidence_snapshot_fkey",
            "connection_review_items_instance_fkey",
            "connection_review_snapshots_instance_fkey",
        ):
            assert f"add constraint {name}" in sql
        assert "review_instance_id, project_id, review_revision" in sql
        assert "review_instance_id, project_id, review_revision, review_package_id" in sql

    def test_it_maps_nothing_and_preserves_append_only_privileges(self):
        sql = self._sql()
        lowered = sql.lower()
        assert "M67H1_REFUSED_UNMAPPED_INSTANCE" in sql
        assert not re.search(r"(?i)\bupdate\s+public\.", sql)
        assert not re.search(r"(?i)\bdelete\s+from\b", sql)
        assert not re.search(r"(?i)\binsert\s+into\b", sql)
        assert not re.search(r"(?im)^\s*(grant|revoke)\b", sql)
        assert "drop trigger" not in lowered
        assert "connection_review_items_append_only" in sql
        assert "welded_review_evidence_append_only" in sql
        assert "commit;" in lowered
        assert "notify pgrst, 'reload schema';" in lowered

    def test_it_does_not_replace_the_snapshot_writer(self):
        sql = self._sql()
        assert "record_connection_review_snapshot(" not in sql.replace(
            "record_connection_review_snapshot_with_welded_evidence(", "")
        assert "create or replace function public.read_welded_review_evidence" in sql
        assert "count(distinct other.review_instance_id)" in sql

    def test_it_trips_no_repository_text_guard(self):
        lowered = self._sql().lower()
        for forbidden in (
            "j19", "production_review", "alter table public.projects",
            "projects.status", "connection_review_findings",
            "connection_review_readings", "connection_review_outputs",
        ):
            assert forbidden.lower() not in lowered, forbidden
