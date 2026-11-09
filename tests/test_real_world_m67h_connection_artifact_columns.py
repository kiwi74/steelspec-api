"""M67H — DURABLE ARTIFACT REFERENCES ARE RECORDED WITH THE REVISION.

WHAT THIS FILE PROVES, LOCALLY
==============================
M67G's `artifact_reference` is returned in the resolve response and survives no
longer than that response. The project pointer is one last-write value and is
deliberately not an instance reference. M67H records the durable path and the
digest of the exact uploaded bytes on the review item itself, inside the same
writer transaction as the revision, and exposes them through the existing
authorized review read.

This module proves, without a live database or storage service:

  * the reference is a COMPLETE pair or absent — never a half-address;
  * a local or malformed path is refused, not stored;
  * `to_rows()` carries the pair into `p_items`, and a legacy row reads back as
    absent through `.get()` without failing the whole replay;
  * an untouched package carries its prior reference, while a package this
    revision processed records exactly what it stored (including explicit
    `(None, None)`);
  * a project-scoped read that meets two instances refuses instead of merging;
  * the route refuses a hostile connection identity before any file exists, and
    the contract/dispatch layers apply the same rule;
  * `_deliver_artifact` verifies the digest of the bytes it is about to upload;
  * the migration file is additive, nullable, pair-checked, and does not touch
    the welded writer, the keys, the ACL, or the project pointer.

WHAT IS NOT PROVEN HERE
=======================
Anything requiring a real PostgreSQL or Storage: DDL acceptance, CHECK
enforcement, transaction rollback, PostgREST schema-cache reload, grants/RLS,
and the bytes actually stored in the bucket. Those remain UNVERIFIED and are
reported as such.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import types
from pathlib import Path

os.environ.setdefault("SUPABASE_URL", "https://m67h-columns.test.supabase.co")
os.environ.setdefault(
    "SUPABASE_SERVICE_ROLE_KEY", "m67h-columns-placeholder-not-a-credential")

import pytest  # noqa: E402

import app.cad_engine.connection_review_snapshot as snapshot_module  # noqa: E402
import app.engineering_data.connection_review_repository as store  # noqa: E402
import app.production_fabrication_artifact as artifacts  # noqa: E402
import app.production_review_resolution as resolution  # noqa: E402
from app.cad_engine.connection_identifier import (  # noqa: E402
    is_safe_connection_identifier,
)
from app.cad_engine.connection_review_snapshot import (  # noqa: E402
    ITEM_TABLE_COLUMNS,
    SNAPSHOT_REFUSED_ARTIFACT_REFERENCE,
    SNAPSHOT_REFUSED_INSTANCE_AMBIGUOUS,
    ReviewSnapshot,
    ReviewSnapshotItem,
    SnapshotRefused,
    build_review_snapshot,
    snapshot_item_from_row,
)
from app.cad_engine.exception_resolution import (  # noqa: E402
    ANSWER_CONNECTION_IDENTITY,
    _validate_payload,
)
from app.production_connection_review import (  # noqa: E402
    WorkflowReview,
    _recorded_artifact_references,
)
from app.production_review_wire import workflow_wire  # noqa: E402
from tests.test_real_world_m67f_production_route_package import (  # noqa: E402
    PROJECT,
    OWNER,
    _fresh_workflow,
)

INSTANCE_A = "11111111-1111-4111-8111-111111111111"
INSTANCE_B = "22222222-2222-4222-8222-222222222222"
PACKAGE = "RP-0001"
HASH_A = hashlib.sha256(b"artifact-a").hexdigest()
HASH_B = hashlib.sha256(b"artifact-b").hexdigest()
PATH_A = f"{OWNER}/{PROJECT}/package-r1-i{INSTANCE_A}-{PACKAGE}/fabrication.pdf"
PATH_B = f"{OWNER}/{PROJECT}/package-r1-i{INSTANCE_B}-{PACKAGE}/fabrication.pdf"
REPO = Path(__file__).resolve().parents[1]


# ======================================================================================
# A minimal PostgREST double: tables, eq filters, recorded reads.
# ======================================================================================
class _Result:
    def __init__(self, data):
        self.data = data


class _Query:
    def __init__(self, rows, log, table):
        self.rows = rows
        self.log = log
        self.table = table
        self.filters = []
        self.selected = None

    def select(self, columns):
        self.selected = columns
        return self

    def eq(self, column, value):
        self.filters.append((column, value))
        return self

    def execute(self):
        self.log.append((self.table, self.selected, tuple(self.filters)))
        return _Result([
            row for row in self.rows
            if all(row.get(column) == value for column, value in self.filters)
        ])


class _Client:
    def __init__(self, tables):
        self.tables = tables
        self.log = []

    def table(self, name):
        return _Query(self.tables.get(name, []), self.log, name)


def _header(instance, revision=1):
    return {
        "project_id": PROJECT,
        "review_revision": revision,
        "review_instance_id": instance,
        "project_status": "REVIEW",
        "evidence_identity": {},
        "evidence_run_ids": [],
    }


def _item_row(instance, path, sha, package=PACKAGE):
    row = {
        "project_id": PROJECT,
        "review_revision": 1,
        "review_instance_id": instance,
        "review_package_id": package,
        "connection_id": package,
        "decision": "AUTO",
        "output_status": "GENERATED",
        "verification_status": "VERIFIED",
        "last_processed_revision": 1,
        "blocker_codes": [],
        "warning_codes": [],
        "ai_readings": {},
        "evidence": {},
        "provenance": {},
        "tasks": [],
        "generated_files": ["/tmp/local/artifact.pdf"],
        "durable_artifact_path": path,
        "durable_artifact_sha256": sha,
    }
    assert set(row) >= {name for name, _, _, _ in ITEM_TABLE_COLUMNS}
    return row


# ======================================================================================
# 1. The model: a complete pair or nothing.
# ======================================================================================
class TestTheDurableReferenceIsAPairOrAbsent:
    def test_defaults_are_absent_and_existing_construction_is_unchanged(self):
        item = ReviewSnapshotItem(
            review_package_id=PACKAGE, connection_id=None, decision="REVIEW",
            output_status=None, verification_status=None, last_processed_revision=None,
            blocker_codes=(), warning_codes=(), ai_readings={}, evidence={},
            provenance={}, tasks=(), generated_files=(),
        )
        assert item.durable_artifact_path is None
        assert item.durable_artifact_sha256 is None

    @pytest.mark.parametrize("path,sha", [
        (PATH_A, None),
        (None, HASH_A),
        (PATH_A, "A" * 64),
        (PATH_A, "not-a-digest"),
        ("/tmp/local/fabrication.pdf", HASH_A),
        ("owner/project/../fabrication.pdf", HASH_A),
        ("owner/project/segment/other.pdf", HASH_A),
        (f"{OWNER}/{PROJECT}/segment/fabrication.pdf\x00", HASH_A),
    ])
    def test_a_half_or_malformed_reference_is_refused(self, path, sha):
        with pytest.raises(SnapshotRefused) as caught:
            ReviewSnapshotItem(
                review_package_id=PACKAGE, connection_id=None, decision="AUTO",
                output_status="GENERATED", verification_status="VERIFIED",
                last_processed_revision=1, blocker_codes=(), warning_codes=(),
                ai_readings={}, evidence={}, provenance={}, tasks=(),
                generated_files=(), durable_artifact_path=path,
                durable_artifact_sha256=sha,
            )
        assert caught.value.code == SNAPSHOT_REFUSED_ARTIFACT_REFERENCE

    def test_the_keys_cross_as_present_nulls_or_values(self):
        item = ReviewSnapshotItem(
            review_package_id=PACKAGE, connection_id=None, decision="AUTO",
            output_status="GENERATED", verification_status="VERIFIED",
            last_processed_revision=1, blocker_codes=(), warning_codes=(),
            ai_readings={}, evidence={}, provenance={}, tasks=(),
            generated_files=(), durable_artifact_path=PATH_A,
            durable_artifact_sha256=HASH_A,
        )
        snap = ReviewSnapshot(
            project_id=PROJECT, review_revision=1, project_status="REVIEW",
            evidence_identity={}, evidence_run_ids=(), items=(item,),
            review_instance_id=INSTANCE_A,
        )
        _header_row, rows = snap.to_rows()
        assert rows[0]["durable_artifact_path"] == PATH_A
        assert rows[0]["durable_artifact_sha256"] == HASH_A
        wire = json.loads(json.dumps(rows[0]))
        assert wire["durable_artifact_path"] == PATH_A

    def test_a_legacy_row_reads_as_absent_without_failing_the_replay(self):
        row = _item_row(INSTANCE_A, None, None)
        row.pop("durable_artifact_path")
        row.pop("durable_artifact_sha256")
        item = snapshot_item_from_row(row)
        assert item.durable_artifact_path is None
        assert item.durable_artifact_sha256 is None
        # The pre-existing fail-closed rule still applies to required columns.
        missing = dict(row)
        missing.pop("generated_files")
        with pytest.raises(ValueError, match="generated_files"):
            snapshot_item_from_row(missing)

    def test_a_local_path_is_never_promoted_from_generated_files(self):
        row = _item_row(INSTANCE_A, None, None)
        row["generated_files"] = ["/tmp/local/artifact.pdf"]
        item = snapshot_item_from_row(row)
        assert item.generated_files == ("/tmp/local/artifact.pdf",)
        assert item.durable_artifact_path is None


# ======================================================================================
# 2. Carry-forward: one rule, three outcomes.
# ======================================================================================
class TestTheCarryForwardRule:
    @staticmethod
    def _prior(path=PATH_A, sha=HASH_A):
        return ReviewSnapshotItem(
            review_package_id=PACKAGE, connection_id=None, decision="AUTO",
            output_status="GENERATED", verification_status="VERIFIED",
            last_processed_revision=1, blocker_codes=(), warning_codes=(),
            ai_readings={}, evidence={}, provenance={}, tasks=(),
            generated_files=(), durable_artifact_path=path,
            durable_artifact_sha256=sha,
        )

    def test_an_untouched_item_carries_the_prior_reference(self):
        assert snapshot_module._durable_for_item(
            self._prior(), None, named=False, where="x") == (PATH_A, HASH_A)

    def test_a_processed_item_records_its_own_pair_even_when_absent(self):
        assert snapshot_module._durable_for_item(
            self._prior(), (None, None), named=True, where="x") == (None, None)
        assert snapshot_module._durable_for_item(
            self._prior(), (PATH_B, HASH_B), named=True, where="x") == (PATH_B, HASH_B)

    def test_no_prior_and_not_named_records_nothing(self):
        assert snapshot_module._durable_for_item(
            None, None, named=False, where="x") == (None, None)

    def test_a_named_half_pair_is_refused(self):
        with pytest.raises(SnapshotRefused):
            snapshot_module._durable_for_item(
                self._prior(), (PATH_B, None), named=True, where="x")


# ======================================================================================
# 3. The builder writes the pair into the item and names its instance.
# ======================================================================================
def test_the_builder_records_the_supplied_reference_and_instance(tmp_path):
    workflow, _group = _fresh_workflow(tmp_path)
    package_id = workflow.connections[0].package_id
    snap = build_review_snapshot(
        workflow,
        project_id=PROJECT,
        evidence_rows={"steel_members": (), "connections": ()},
        durable_references={package_id: (PATH_A, HASH_A)},
        review_instance_id=INSTANCE_A,
    )
    item = next(item for item in snap.items if item.review_package_id == package_id)
    assert item.durable_artifact_path == PATH_A
    assert item.durable_artifact_sha256 == HASH_A
    assert snap.review_instance_id == INSTANCE_A
    _header, rows = snap.to_rows()
    row = next(row for row in rows if row["review_package_id"] == package_id)
    assert row["durable_artifact_path"] == PATH_A

    # A reference for a package this revision does not contain is a refusal.
    with pytest.raises(SnapshotRefused) as caught:
        build_review_snapshot(
            workflow, project_id=PROJECT,
            evidence_rows={"steel_members": (), "connections": ()},
            durable_references={"RP-9999": (PATH_A, HASH_A)},
        )
    assert caught.value.code == SNAPSHOT_REFUSED_ARTIFACT_REFERENCE


# ======================================================================================
# 4. Project-scoped reads do not merge two instances.
# ======================================================================================
class TestTheProjectScopedReadIsFailClosed:
    def _client(self):
        return _Client({
            store.SNAPSHOT_TABLE: [
                _header(INSTANCE_A), _header(INSTANCE_B),
            ],
            store.ITEM_TABLE: [
                _item_row(INSTANCE_A, PATH_A, HASH_A),
                _item_row(INSTANCE_B, PATH_B, HASH_B),
            ],
        })

    def test_an_unnamed_snapshot_read_refuses_to_choose_or_merge(self):
        client = self._client()
        with pytest.raises(SnapshotRefused) as caught:
            store.load_review_snapshot(PROJECT, 1, client=client)
        assert caught.value.code == SNAPSHOT_REFUSED_INSTANCE_AMBIGUOUS

    def test_a_named_snapshot_read_returns_only_that_instance(self):
        client = self._client()
        snap = store.load_review_snapshot(
            PROJECT, 1, review_instance_id=INSTANCE_A, client=client)
        assert snap.review_instance_id == INSTANCE_A
        assert [item.review_package_id for item in snap.items] == [PACKAGE]
        assert snap.items[0].durable_artifact_path == PATH_A
        assert PATH_B not in json.dumps(snap.to_rows())

    def test_an_unnamed_state_read_states_the_ambiguity(self):
        client = self._client()
        state = store.read_connection_review_state(PROJECT, client=client)
        assert state.code == store.REVIEW_STATE_AMBIGUOUS_MULTI_INSTANCE
        assert state.snapshot is None
        assert state.revisions == ()

    def test_a_named_state_read_returns_that_instances_reference(self):
        client = self._client()
        state = store.read_connection_review_state(
            PROJECT, review_instance_id=INSTANCE_B, client=client)
        assert state.code == store.REVIEW_STATE_RECORDED
        assert state.snapshot.review_instance_id == INSTANCE_B
        assert state.snapshot.items[0].durable_artifact_path == PATH_B


# ======================================================================================
# 5. The record is exposed on the authorized read, additively.
# ======================================================================================
def test_the_recorded_references_are_composed_from_the_snapshot_only():
    item_a = snapshot_item_from_row(_item_row(INSTANCE_A, PATH_A, HASH_A))
    snap = ReviewSnapshot(
        project_id=PROJECT, review_revision=1, project_status="REVIEW",
        evidence_identity={}, evidence_run_ids=(), items=(item_a,),
        review_instance_id=INSTANCE_A,
    )
    state = types.SimpleNamespace(snapshot=snap)
    references = _recorded_artifact_references(state)
    assert references == ({
        "scope": "REVIEW_INSTANCE",
        "review_instance_id": INSTANCE_A,
        "review_revision": 1,
        "review_package_id": PACKAGE,
        "connection_id": PACKAGE,
        "durable_path": PATH_A,
        "sha256": HASH_A,
    },)


def test_an_item_without_a_durable_path_adds_no_reference_entry():
    legacy = snapshot_item_from_row(_item_row(INSTANCE_A, None, None))
    snap = ReviewSnapshot(
        project_id=PROJECT, review_revision=1, project_status="REVIEW",
        evidence_identity={}, evidence_run_ids=(), items=(legacy,),
        review_instance_id=INSTANCE_A,
    )
    assert _recorded_artifact_references(types.SimpleNamespace(snapshot=snap)) == ()


def test_the_ambiguous_refusal_is_a_project_state_conflict():
    from app.main import _status_for_route_refusal
    from app.production_review_resolution import (
        RESOLUTION_REFUSED_INSTANCE_AMBIGUOUS,
        ResolutionRouteRefused,
    )

    refused = ResolutionRouteRefused(
        RESOLUTION_REFUSED_INSTANCE_AMBIGUOUS, "two instances, none named")
    assert _status_for_route_refusal(refused) == 409


def test_the_workflow_wire_emits_the_reference_additively():
    reference = {
        "scope": "REVIEW_INSTANCE", "review_instance_id": INSTANCE_A,
        "review_revision": 1, "review_package_id": PACKAGE,
        "connection_id": PACKAGE, "durable_path": PATH_A, "sha256": HASH_A,
    }
    review = WorkflowReview(
        project_id=PROJECT, identity=(), coverage=(), capture_runs=(),
        reconstructed=None, view=None, refusal_code="", refusal_detail="",
        persisted_code=store.REVIEW_STATE_RECORDED, persisted_revisions=(1,),
        persisted_view=None, recorded_field_readings=(), limitations=(),
        review_instance_id=INSTANCE_A,
        recorded_artifact_references=(reference,),
    )
    wire = workflow_wire(review)
    assert wire["review_instance_id"] == INSTANCE_A
    assert wire["recorded_artifact_references"] == [reference]


# ======================================================================================
# 6. A hostile connection identity is refused before it becomes a filename.
# ======================================================================================
class TestTheConnectionIdentityIsOneSafeSegment:
    @pytest.mark.parametrize("value", [
        "/tmp/absolute-target", "../../escape", "..", ".", "a/b", "a\\b",
        " leading", "trailing ", "line\nbreak", "x" * 201, "", None,
    ])
    def test_hostile_or_invalid_values_are_unsafe(self, value):
        assert not is_safe_connection_identifier(value)

    @pytest.mark.parametrize("value", [
        "C-1", "C1", "RP-0009", "CONN-ARKLES-001", "CONN-SELBY-VIEW-BB",
        "CONN-SARSFIELD-002-VIEW-BB", "CONN-REAL-UB-CAD-001-L2", "PL028",
        "11111111-1111-4111-8111-111111111111",
    ])
    def test_every_legitimate_identifier_is_preserved(self, value):
        assert is_safe_connection_identifier(value)

    def test_the_request_boundary_refuses_before_the_claim(self):
        payload = {
            "task_id": "T1", "task_type": "CONNECTION_IDENTITY",
            "answer_type": ANSWER_CONNECTION_IDENTITY,
            "answer": "../../escape", "evidence": "",
        }
        with pytest.raises(resolution.ResolutionInputRefused) as caught:
            resolution.resolution_from_payload(payload, where="resolutions[0]")
        assert caught.value.code == resolution.INPUT_REFUSED_CONNECTION_IDENTITY

    def test_the_contract_layer_applies_the_same_rule(self):
        with pytest.raises(ValueError):
            _validate_payload(ANSWER_CONNECTION_IDENTITY, "/tmp/absolute-target")
        assert _validate_payload(ANSWER_CONNECTION_IDENTITY, "CONN-ARKLES-001") == (
            "CONN-ARKLES-001")

    def test_the_dispatch_asks_the_same_rule_before_naming_a_path(self):
        source = Path(resolution.__file__).parent.joinpath(
            "cad_engine", "drawing_dispatch.py").read_text()
        assert "is_safe_connection_identifier(connection_id)" in source
        assert "is_safe_connection_identifier(mark)" in source

    def test_the_storage_layer_rule_is_the_same_rule(self):
        # J45's module imports no application module, so the regex is stated
        # twice; this pin is what keeps the two statements equal.
        corpus = [
            "C-1", "CONN-SARSFIELD-002-VIEW-BB", "11111111-1111-4111-8111-111111111111",
            "/tmp/x", "../x", "a/b", "a\\b", "", ".", "..", "x" * 200, "x" * 201,
        ]
        for value in corpus:
            assert artifacts.is_safe_connection_segment(value) == (
                is_safe_connection_identifier(value)), value
        assert artifacts.MAX_SEGMENT_LENGTH == 200


# ======================================================================================
# 7. The uploaded bytes are the verified bytes.
# ======================================================================================
class _Verification:
    def __init__(self, path, sha256, status="VERIFIED"):
        self.artifact_path = path
        self.sha256 = sha256
        self.verification_status = status


class TestTheUploadedDigestIsProven:
    def _deliver(self, monkeypatch, tmp_path, content, recorded, status="VERIFIED"):
        path = tmp_path / "fabrication.pdf"
        path.write_bytes(content)
        calls = []

        def fake_upload(**kwargs):
            calls.append(kwargs["content"])
            return "owner/project/segment/fabrication.pdf"

        monkeypatch.setattr(resolution, "upload_verified_artifact", fake_upload)
        result = resolution._deliver_artifact(
            verification=_Verification(str(path), recorded, status),
            project_id=PROJECT, user_id=OWNER, connection_segment="segment",
            artifact_client=object(),
        )
        return result, calls

    def test_matching_bytes_upload_and_return_their_digest(self, monkeypatch, tmp_path):
        content = b"%PDF-matching"
        result, calls = self._deliver(
            monkeypatch, tmp_path, content, hashlib.sha256(content).hexdigest())
        assert result == (
            "owner/project/segment/fabrication.pdf",
            hashlib.sha256(content).hexdigest(), [])
        assert calls == [content]

    def test_mismatched_bytes_are_not_uploaded(self, monkeypatch, tmp_path):
        result, calls = self._deliver(monkeypatch, tmp_path, b"%PDF-real", HASH_A)
        assert result == (None, None, [resolution.ARTIFACT_HASH_MISMATCH])
        assert calls == []

    def test_a_missing_digest_fails_closed(self, monkeypatch, tmp_path):
        result, calls = self._deliver(monkeypatch, tmp_path, b"%PDF-real", None)
        assert result == (None, None, [resolution.ARTIFACT_HASH_MISSING])
        assert calls == []

    def test_an_unverified_artifact_is_not_read_or_uploaded(self, monkeypatch, tmp_path):
        result, calls = self._deliver(
            monkeypatch, tmp_path, b"%PDF-real", HASH_A, status="FAILED")
        assert result == (None, None, [resolution.ARTIFACT_NOT_VERIFIED])
        assert calls == []


# ======================================================================================
# 8. A filesystem failure is a named refusal, not a raw OSError.
# ======================================================================================
def test_a_workspace_creation_failure_is_named(monkeypatch, tmp_path):
    original = Path.mkdir

    def fail_for_segment(self, *args, **kwargs):
        if self.name == "CONN-1":
            raise OSError("disk full")
        return original(self, *args, **kwargs)

    monkeypatch.setattr(Path, "mkdir", fail_for_segment)
    with pytest.raises(artifacts.ArtifactRefused) as caught:
        artifacts.connection_workspace(
            "11111111-1111-4111-8111-111111111111", "CONN-1", working_dir=tmp_path)
    assert caught.value.code == artifacts.ARTIFACT_REFUSED_UNUSABLE_WORKING_DIR


# ======================================================================================
# 9. The migration is additive, nullable and preserves the writer contract.
# ======================================================================================
class TestTheMigrationIsAdditiveAndNullable:
    #: The exact M67H file. A second `*m67h*` file exists (M67H1, the instance-key
    #: migration), so a glob is not an identity.
    FILE = "20261024000000_m67h_durable_artifact_reference.sql"

    def _path(self):
        path = REPO / "supabase" / "migrations" / self.FILE
        assert path.exists(), path
        return path

    def _sql(self):
        return self._path().read_text()

    def test_it_is_followed_only_by_the_instance_key_migration(self):
        names = sorted(path.name for path in (REPO / "supabase" / "migrations").glob("*.sql"))
        assert self.FILE in names
        assert names[names.index(self.FILE) + 1] == (
            "20261024010000_m67h1_instance_scoped_review_keys.sql"
        )

    def test_it_refuses_to_strip_writer_attributes_and_states_apply_order(self):
        sql = self._sql()
        assert "M67H_REFUSED_WRITER_ATTRIBUTES" in sql
        assert "M67H_REFUSED_WRITER_ATTRIBUTES_CHANGED" in sql
        assert "K1C-1 -> M67H -> M67H1" in sql

    def test_the_columns_are_nullable_text_with_no_default_or_backfill(self):
        sql = self._sql()
        assert re.search(
            r"add column durable_artifact_path text", sql)
        assert re.search(
            r"add column durable_artifact_sha256 text", sql)
        alter = sql.split("alter table public.connection_review_items", 1)[1]
        alter = alter.split(";", 1)[0].lower()
        assert "not null" not in alter
        assert "default" not in alter
        assert not re.search(r"(?i)\bupdate\s+public\.connection_review_items", sql)
        assert not re.search(r"(?i)\bdelete\s+from\s+public\.connection_review_items", sql)

    def test_the_pair_and_formats_are_enforced(self):
        sql = self._sql()
        assert "(durable_artifact_path is null) = (durable_artifact_sha256 is null)" in sql
        assert "durable_artifact_sha256 ~ '^[0-9a-f]{64}$'" in sql
        assert "btrim(durable_artifact_path) <> ''" in sql
        assert "position(chr(92) in durable_artifact_path) = 0" in sql
        assert "durable_artifact_path !~ '(^|/)\\.\\.?(/|$)'" in sql
        assert "durable_artifact_path ~ '/fabrication\\.pdf$'" in sql

    def test_the_base_writer_records_both_columns_and_keeps_its_signature(self):
        sql = self._sql()
        assert sql.count("create or replace function public.record_connection_review_snapshot") == 1
        assert "p_review_instance_id uuid default null" in sql
        assert "durable_artifact_path, durable_artifact_sha256)" in sql
        assert "v_item->>'durable_artifact_path'" in sql
        assert "v_item->>'durable_artifact_sha256'" in sql
        # No second writer and no key/ACL/RLS/trigger change.
        assert "record_connection_review_snapshot_with_welded_evidence" not in sql
        assert not re.search(r"(?i)\bdrop\s+(table|column|constraint|function)\b", sql)
        assert not re.search(r"(?i)\b(grant|revoke)\s+execute\b", sql)
        assert "notify pgrst, 'reload schema';" in sql

    def test_it_trips_no_repository_text_guard(self):
        sql = self._sql()
        lowered = sql.lower()
        for forbidden in ("j19", "production_review", "alter table public.projects",
                          "projects.status", "connection_review_findings",
                          "connection_review_readings", "connection_review_outputs"):
            assert forbidden.lower() not in lowered, forbidden
        assert "begin;" in lowered and "commit;" in lowered

    def test_the_welded_writer_is_left_to_its_delegation(self):
        source = (REPO / "supabase" / "migrations" /
                  "20261022000000_m65_welded_evidence_topology.sql").read_text()
        # The welded writer has no item INSERT; it forwards `p_items` to the base writer.
        assert "perform public.record_connection_review_snapshot(" in source
        assert "insert into public.connection_review_items" not in source


# ======================================================================================
# 10. M67G/M67F protections are unchanged.
# ======================================================================================
def test_the_legacy_path_grammar_is_untouched():
    legacy = artifacts.connection_artifact_segment(PACKAGE, None, 3)
    assert legacy == PACKAGE
    scoped = artifacts.connection_artifact_segment(PACKAGE, INSTANCE_A, 3)
    assert scoped == f"package-r3-i{INSTANCE_A}-{PACKAGE}"
