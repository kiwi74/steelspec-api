#!/usr/bin/env python3
"""Offline tests for evidence_tool.py. No database, network or credential access."""

import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
TOOL = os.path.join(HERE, "evidence_tool.py")
ZERO64 = "0" * 64
HEX64 = "a" * 64


def target():
    return {"kind": "direct", "host_sha256": "1" * 64, "user_sha256": "2" * 64,
            "ref_sha256": "3" * 64, "ca_sha256": "4" * 64}


def probe():
    return {
        "kit": "M67H6Q3",
        "captured_at_utc": "2026-10-22T00:00:00.000000+00:00",
        "database": {
            "name": "postgres", "user": "postgres", "session_user": "postgres",
            "server_version_num": "170006", "server_encoding": "UTF8",
            "datcollate": "C.UTF-8", "datctype": "C.UTF-8",
            "in_recovery": False, "transaction_read_only": "on",
            "default_transaction_read_only": "on", "role": "none",
            "application_name": "m67h6q3_probe",
        },
        "database_oid": 5,
        "serialization": {
            "timezone": "UTC", "datestyle": "ISO, YMD", "intervalstyle": "iso_8601",
            "bytea_output": "hex", "extra_float_digits": "3", "client_encoding": "UTF8",
        },
        "ssl": {"in_use": True, "version": "TLSv1.3",
                "cipher": "TLS_AES_256_GCM_SHA384", "bits": 256},
        "relations": [{"relname": "connection_review_items", "oid": 16384,
                       "owner": "postgres", "relrowsecurity": True,
                       "relforcerowsecurity": False, "policy_count": 0, "acl": ""}],
        "columns": [{"table_name": "connection_review_items", "attnum": 1,
                     "attname": "project_id", "data_type": "uuid",
                     "attnotnull": True, "default_expr": None,
                     "identity": "", "generated": ""}],
        "constraints": [],
        "indexes": [],
        "triggers": [],
        "functions": [{"proname": "f", "oid": 100, "signature": "f()",
                       "owner": "postgres", "prosecdef": False, "volatility": "v",
                       "proconfig": None, "procost": "100", "acl": "",
                       "body_md5": "aa", "body_length": 10, "overloads": 1}],
        "table_privileges": [],
        "function_privileges": [],
        "row_schema": {"connection_review_items": "shape1"},
        "rows": [{"table_name": "connection_review_items", "n": 0,
                  "digest": "d41d8cd98f00b204e9800998ecf8427e"}],
        "sessions": {"client_backends": 1, "idle_in_transaction": 0,
                     "open_transactions": 0, "review_queries": 0},
        "locks": {"review_table_locks": 0, "waiting_on_review_tables": 0},
        "prepared_xacts": 0,
        "replication_slots": 0,
        "system_identifier": "1234567890123456789",
        "system_identifier_status": "captured_in_probe",
    }


def canon(obj):
    return (json.dumps(obj, sort_keys=True, separators=(",", ":"),
                       ensure_ascii=True, allow_nan=False) + "\n").encode("ascii")


class EvidenceToolTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="m67h6q3-tests-")
        self.addCleanup(shutil.rmtree, self.tmp)

    def path(self, name):
        return os.path.join(self.tmp, name)

    def run_tool(self, *args):
        return subprocess.run(
            [sys.executable, "-I", "-S", "-P", "-B", TOOL] + list(args),
            capture_output=True, text=True)

    def build(self, data, out, target_data=None, extra=()):
        probe_path = self.path("probe-" + out + ".json")
        target_path = self.path("target-" + out + ".json")
        with open(probe_path, "wb") as handle:
            handle.write(json.dumps(data).encode("utf-8"))
        with open(target_path, "wb") as handle:
            handle.write(json.dumps(target_data or target()).encode("utf-8"))
        result = self.run_tool(
            "build", "--probe", probe_path, "--target", target_path,
            "--manifest-sha", HEX64, "--probe-sql-sha", "b" * 64,
            "--out", self.path(out), *extra)
        return result, self.path(out)

    def verify(self, baseline, current, extra=()):
        return self.run_tool("verify", baseline, current, *extra)

    def refresh_sidecar(self, path):
        with open(path, "rb") as handle:
            raw = handle.read()
        with open(path + ".sha256", "w", encoding="ascii") as handle:
            handle.write(hashlib.sha256(raw).hexdigest() + "\n")

    def assertBuildOk(self, result):
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_unchanged_verifies(self):
        r, unused = self.build(probe(), "baseline.json")
        self.assertBuildOk(r)
        r, unused = self.build(probe(), "current.json")
        self.assertBuildOk(r)
        v = self.verify(self.path("baseline.json"), self.path("current.json"))
        self.assertEqual(v.returncode, 0, v.stdout + v.stderr)
        self.assertIn("VERIFY OK", v.stdout)

    def test_one_altered_byte_fails(self):
        r, unused = self.build(probe(), "baseline.json")
        self.assertBuildOk(r)
        path = self.path("baseline.json")
        with open(path, "rb") as handle:
            raw = handle.read()
        marker = b'"postgres"'
        index = raw.index(marker)
        with open(path, "wb") as handle:
            handle.write(raw[:index] + b'"postgrez"' + raw[index + len(marker):])
        r, unused = self.build(probe(), "current.json")
        self.assertBuildOk(r)
        v = self.verify(path, self.path("current.json"))
        self.assertEqual(v.returncode, 4, v.stdout)
        self.assertIn("SIDECAR_MISMATCH", v.stdout)

    def test_volatile_only_verifies(self):
        r, unused = self.build(probe(), "baseline.json")
        self.assertBuildOk(r)
        changed = probe()
        changed["captured_at_utc"] = "2030-01-01T00:00:00.000000+00:00"
        changed["sessions"]["client_backends"] = 9
        changed["locks"]["review_table_locks"] = 2
        changed["prepared_xacts"] = 3
        changed["replication_slots"] = 7
        r, unused = self.build(changed, "current.json")
        self.assertBuildOk(r)
        v = self.verify(self.path("baseline.json"), self.path("current.json"))
        self.assertEqual(v.returncode, 0, v.stdout + v.stderr)
        self.assertIn("VERIFY OK", v.stdout)

    def test_stable_change_fails(self):
        r, unused = self.build(probe(), "baseline.json")
        self.assertBuildOk(r)
        changed = probe()
        changed["relations"][0]["owner"] = "attacker"
        r, unused = self.build(changed, "current.json")
        self.assertBuildOk(r)
        v = self.verify(self.path("baseline.json"), self.path("current.json"))
        self.assertEqual(v.returncode, 1, v.stdout)
        self.assertIn("STABLE_SECTION_CHANGED: relations", v.stdout)

    def test_target_change_fails(self):
        r, unused = self.build(probe(), "baseline.json")
        self.assertBuildOk(r)
        changed_target = target()
        changed_target["host_sha256"] = "9" * 64
        r, unused = self.build(probe(), "current.json", target_data=changed_target)
        self.assertBuildOk(r)
        v = self.verify(self.path("baseline.json"), self.path("current.json"))
        self.assertEqual(v.returncode, 1, v.stdout)
        self.assertIn("STABLE_SECTION_CHANGED: target", v.stdout)

    def test_missing_sidecar_fails(self):
        r, unused = self.build(probe(), "baseline.json")
        self.assertBuildOk(r)
        os.remove(self.path("baseline.json.sha256"))
        r, unused = self.build(probe(), "current.json")
        self.assertBuildOk(r)
        v = self.verify(self.path("baseline.json"), self.path("current.json"))
        self.assertEqual(v.returncode, 4)
        self.assertIn("SIDECAR_MISSING", v.stdout)

    def test_wrong_sidecar_fails(self):
        r, unused = self.build(probe(), "baseline.json")
        self.assertBuildOk(r)
        with open(self.path("baseline.json.sha256"), "w", encoding="ascii") as handle:
            handle.write(ZERO64 + "\n")
        r, unused = self.build(probe(), "current.json")
        self.assertBuildOk(r)
        v = self.verify(self.path("baseline.json"), self.path("current.json"))
        self.assertEqual(v.returncode, 4)
        self.assertIn("SIDECAR_MISMATCH", v.stdout)

    def test_newline_removed_fails(self):
        r, unused = self.build(probe(), "baseline.json")
        self.assertBuildOk(r)
        path = self.path("baseline.json")
        with open(path, "rb") as handle:
            raw = handle.read()
        with open(path, "wb") as handle:
            handle.write(raw[:-1])
        r, unused = self.build(probe(), "current.json")
        self.assertBuildOk(r)
        v = self.verify(path, self.path("current.json"))
        self.assertEqual(v.returncode, 4)
        self.assertIn("SIDECAR_MISMATCH", v.stdout)
        self.refresh_sidecar(path)
        v = self.verify(path, self.path("current.json"))
        self.assertEqual(v.returncode, 4)
        self.assertIn("DOCUMENT_NO_FINAL_NEWLINE", v.stdout)

    def test_extra_newline_fails(self):
        r, unused = self.build(probe(), "baseline.json")
        self.assertBuildOk(r)
        path = self.path("baseline.json")
        with open(path, "ab") as handle:
            handle.write(b"\n")
        self.refresh_sidecar(path)
        r, unused = self.build(probe(), "current.json")
        self.assertBuildOk(r)
        v = self.verify(path, self.path("current.json"))
        self.assertEqual(v.returncode, 4)
        self.assertIn("DOCUMENT_EXTRA_FINAL_NEWLINE", v.stdout)

    def test_tampered_stable_digest_fails(self):
        r, unused = self.build(probe(), "baseline.json")
        self.assertBuildOk(r)
        path = self.path("baseline.json")
        with open(path, "rb") as handle:
            document = json.loads(handle.read())
        document["stable_sha256"] = ZERO64
        with open(path, "wb") as handle:
            handle.write(canon(document))
        self.refresh_sidecar(path)
        r, unused = self.build(probe(), "current.json")
        self.assertBuildOk(r)
        v = self.verify(path, self.path("current.json"))
        self.assertEqual(v.returncode, 4)
        self.assertIn("STABLE_DIGEST_MISMATCH", v.stdout)

    def test_schema_change_not_reported_as_content_change(self):
        r, unused = self.build(probe(), "baseline.json")
        self.assertBuildOk(r)
        changed = probe()
        changed["row_schema"]["connection_review_items"] = "shape2"
        changed["rows"][0]["digest"] = "f" * 32
        r, unused = self.build(changed, "current.json")
        self.assertBuildOk(r)
        v = self.verify(self.path("baseline.json"), self.path("current.json"))
        self.assertEqual(v.returncode, 1)
        self.assertIn("ROW_DIGEST_SCHEMA_CHANGED", v.stdout)
        self.assertNotIn("ROW_CONTENT_CHANGED", v.stdout)

    def test_same_schema_digest_change_is_content_change(self):
        r, unused = self.build(probe(), "baseline.json")
        self.assertBuildOk(r)
        changed = probe()
        changed["rows"][0]["digest"] = "f" * 32
        r, unused = self.build(changed, "current.json")
        self.assertBuildOk(r)
        v = self.verify(self.path("baseline.json"), self.path("current.json"))
        self.assertEqual(v.returncode, 1)
        self.assertIn("ROW_CONTENT_CHANGED", v.stdout)

    def test_key_order_does_not_change_bytes(self):
        r, unused = self.build(probe(), "one.json")
        self.assertBuildOk(r)
        reordered = {key: probe()[key] for key in reversed(list(probe()))}
        r, unused = self.build(reordered, "two.json")
        self.assertBuildOk(r)
        with open(self.path("one.json"), "rb") as first, \
             open(self.path("two.json"), "rb") as second:
            self.assertEqual(first.read(), second.read())

    def test_unicode_is_escaped_deterministically(self):
        data = probe()
        data["relations"][0]["relname"] = "café"
        r, unused = self.build(data, "baseline.json")
        self.assertBuildOk(r)
        with open(self.path("baseline.json"), "rb") as handle:
            raw = handle.read()
        self.assertTrue(raw.isascii())
        self.assertIn(b"caf\\u00e9", raw)
        r, unused = self.build(data, "current.json")
        self.assertBuildOk(r)
        self.assertEqual(self.verify(self.path("baseline.json"),
                                     self.path("current.json")).returncode, 0)

    def test_float_is_refused(self):
        data = probe()
        data["functions"][0]["procost"] = 1.5
        r, unused = self.build(data, "baseline.json")
        self.assertEqual(r.returncode, 4, r.stdout)
        self.assertIn("FLOAT_NOT_ALLOWED", r.stdout)

    def test_duplicate_key_is_refused(self):
        r, unused = self.build(probe(), "baseline.json")
        self.assertBuildOk(r)
        path = self.path("baseline.json")
        with open(path, "rb") as handle:
            raw = handle.read()
        raw = raw.replace(b'{"captured_at_utc"',
                          b'{"kit":"M67H6Q3","captured_at_utc"', 1)
        with open(path, "wb") as handle:
            handle.write(raw)
        self.refresh_sidecar(path)
        r, unused = self.build(probe(), "current.json")
        self.assertBuildOk(r)
        v = self.verify(path, self.path("current.json"))
        self.assertEqual(v.returncode, 4)
        self.assertIn("DUPLICATE_KEY", v.stdout)

    def test_unknown_probe_field_is_refused(self):
        data = probe()
        data["unclassified"] = 1
        r, unused = self.build(data, "baseline.json")
        self.assertEqual(r.returncode, 4)
        self.assertIn("PROBE_SCHEMA", r.stdout)

    def test_identity_mismatch_fails(self):
        r, unused = self.build(probe(), "baseline.json")
        self.assertBuildOk(r)
        changed = probe()
        changed["database_oid"] = 6
        r, unused = self.build(changed, "current.json")
        self.assertBuildOk(r)
        v = self.verify(self.path("baseline.json"), self.path("current.json"))
        self.assertEqual(v.returncode, 1)
        self.assertIn("MISMATCH: identity differs", v.stdout)

    def test_wrong_database_is_refused(self):
        changed = probe()
        changed["database"]["name"] = "other"
        r, unused = self.build(changed, "baseline.json")
        self.assertEqual(r.returncode, 4)
        self.assertIn("IDENTITY_DB_MISMATCH", r.stdout)

    def test_wrong_role_is_refused(self):
        changed = probe()
        changed["database"]["user"] = "service_role"
        r, unused = self.build(changed, "baseline.json")
        self.assertEqual(r.returncode, 4)
        self.assertIn("IDENTITY_ROLE_MISMATCH", r.stdout)

    def test_replica_is_refused(self):
        changed = probe()
        changed["database"]["in_recovery"] = True
        r, unused = self.build(changed, "baseline.json")
        self.assertEqual(r.returncode, 4)
        self.assertIn("IDENTITY_IN_RECOVERY", r.stdout)

    def test_not_read_only_is_refused(self):
        changed = probe()
        changed["database"]["transaction_read_only"] = "off"
        r, unused = self.build(changed, "baseline.json")
        self.assertEqual(r.returncode, 4)
        self.assertIn("IDENTITY_NOT_READ_ONLY", r.stdout)

    def test_default_not_read_only_is_refused(self):
        changed = probe()
        changed["database"]["default_transaction_read_only"] = "off"
        r, unused = self.build(changed, "baseline.json")
        self.assertEqual(r.returncode, 4)
        self.assertIn("IDENTITY_DEFAULT_NOT_READ_ONLY", r.stdout)

    def test_missing_system_identifier_is_refused(self):
        changed = probe()
        changed["system_identifier"] = ""
        r, unused = self.build(changed, "baseline.json")
        self.assertEqual(r.returncode, 4)
        self.assertIn("IDENTITY_SYSTEM_IDENTIFIER_UNAVAILABLE", r.stdout)

    def test_pinned_system_identifier_mismatch_is_refused(self):
        r, unused = self.build(probe(), "baseline.json",
                               extra=("--expected-system-id", "999"))
        self.assertEqual(r.returncode, 4)
        self.assertIn("IDENTITY_SYSTEM_IDENTIFIER_MISMATCH", r.stdout)

    def test_old_tls_is_refused(self):
        changed = probe()
        changed["ssl"]["version"] = "TLSv1.1"
        r, unused = self.build(changed, "baseline.json")
        self.assertEqual(r.returncode, 4)
        self.assertIn("IDENTITY_TLS_VERSION", r.stdout)

    def test_expected_file_digest_is_enforced(self):
        r, unused = self.build(probe(), "baseline.json")
        self.assertBuildOk(r)
        v = self.run_tool("check-document", "--document", self.path("baseline.json"),
                          "--expected-file-sha256", ZERO64)
        self.assertEqual(v.returncode, 4)
        self.assertIn("BASELINE_ANCHOR_MISMATCH", v.stdout)


if __name__ == "__main__":
    unittest.main()
