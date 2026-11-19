"""M2.0 — central Sarsfield/Cecil source resolver tests."""
from __future__ import annotations

import hashlib
import json

from tests import source_paths


def _write(path, data: bytes):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return path


def test_sarsfield_resolution_order_is_environment_then_known_roots(
        tmp_path, monkeypatch):
    monkeypatch.setenv(source_paths.SARSFIELD_ENV, str(tmp_path))
    monkeypatch.delenv(source_paths.SARSFIELD_LEGACY_ENV, raising=False)
    roots = source_paths.sarsfield_candidates()
    assert roots[0] == tmp_path
    assert source_paths.Path("/Users/chad/sarsfield-source") in roots
    assert source_paths.Path(
        "/Users/chad/Documents/Blair docs/60 Sarsfield") in roots


def test_legacy_sarsfield_environment_is_honoured_after_the_new_variable(
        tmp_path, monkeypatch):
    new_root = tmp_path / "new"
    old_root = tmp_path / "old"
    monkeypatch.setenv(source_paths.SARSFIELD_ENV, str(new_root))
    monkeypatch.setenv(source_paths.SARSFIELD_LEGACY_ENV, str(old_root))
    roots = source_paths.sarsfield_candidates()
    assert roots[0] == new_root
    assert roots[1] == old_root


def test_legacy_sarsfield_environment_is_used_when_new_is_unset(
        tmp_path, monkeypatch):
    old_root = tmp_path / "old"
    monkeypatch.delenv(source_paths.SARSFIELD_ENV, raising=False)
    monkeypatch.setenv(source_paths.SARSFIELD_LEGACY_ENV, str(old_root))
    assert source_paths.sarsfield_candidates()[0] == old_root


def test_a_complete_fake_root_is_resolved_and_hashed(tmp_path, monkeypatch):
    monkeypatch.setenv(source_paths.SARSFIELD_ENV, str(tmp_path))
    payloads = {
        name: f"fixture:{name}".encode("utf-8")
        for name in source_paths.SARSFIELD_FILES
    }
    for name, payload in payloads.items():
        _write(tmp_path / name, payload)

    assert source_paths.sarsfield_source_dir() == tmp_path
    resolved = source_paths.sarsfield_path("ASSY.pdf")
    assert resolved == tmp_path / "ASSY.pdf"
    assert resolved.is_file()

    provenance = source_paths.sarsfield_provenance()
    assert provenance["available"] is True
    record = provenance["files"]["ASSY.pdf"]
    assert record["sha256"] == hashlib.sha256(payloads["ASSY.pdf"]).hexdigest()
    assert record["byte_size"] == len(payloads["ASSY.pdf"])


def test_missing_source_is_reported_not_invented(tmp_path, monkeypatch):
    monkeypatch.setenv(source_paths.SARSFIELD_ENV, str(tmp_path))
    # Force the resolver to see only the empty temporary root.
    monkeypatch.setattr(
        source_paths, "sarsfield_candidates", lambda: (tmp_path,))
    assert source_paths.sarsfield_source_dir() is None
    missing = source_paths.sarsfield_path("ASSY.pdf")
    assert missing == tmp_path / "ASSY.pdf"
    assert missing.is_file() is False
    record = source_paths.file_provenance(missing)
    assert record["available"] is False
    assert "sha256" not in record
    assert str(tmp_path) in source_paths.sarsfield_missing_reason()
    provenance = source_paths.sarsfield_provenance()
    assert provenance["available"] is False
    assert provenance["files"] == {}


def test_cecil_resolution_and_pairing_provenance(tmp_path, monkeypatch):
    pairing = tmp_path / "pairing.json"
    pairing.write_text(json.dumps({"job": "synthetic"}), encoding="utf-8")
    monkeypatch.setenv(source_paths.CECIL_ENV, str(tmp_path))
    monkeypatch.setenv(source_paths.CECIL_PAIRING_ENV, str(pairing))
    payloads = {
        name: f"cecil:{name}".encode("utf-8")
        for name in source_paths.CECIL_FILES
    }
    for name, payload in payloads.items():
        _write(tmp_path / name, payload)

    assert source_paths.cecil_source_dir() == tmp_path
    assert source_paths.cecil_pairing_path() == pairing
    assert source_paths.cecil_available() is True
    provenance = source_paths.cecil_provenance()
    assert provenance["available"] is True
    assert provenance["pairing_json"]["sha256"] == hashlib.sha256(
        pairing.read_bytes()).hexdigest()
    assert provenance["files"]["36113_26 Cecil Road, Milford_COORDINATION.pdf"][
        "sha256"] == hashlib.sha256(
            payloads["36113_26 Cecil Road, Milford_COORDINATION.pdf"]).hexdigest()


def test_cecil_missing_pairing_is_reported(tmp_path, monkeypatch):
    monkeypatch.setenv(source_paths.CECIL_ENV, str(tmp_path))
    monkeypatch.setenv(
        source_paths.CECIL_PAIRING_ENV, str(tmp_path / "absent.json"))
    assert source_paths.cecil_available() is False
    reason = source_paths.cecil_missing_reason()
    assert "pairing JSON" in reason
    provenance = source_paths.cecil_provenance()
    assert provenance["available"] is False
    assert "sha256" not in provenance["pairing_json"]


def test_source_manifest_has_both_paths_and_no_invented_hashes():
    manifest = source_paths.source_manifest()
    assert set(manifest) == {"sarsfield", "cecil"}
    for section in manifest.values():
        assert "available" in section
        if not section.get("available"):
            assert not section.get("files")
            assert section.get("reason")
        for record in (section.get("files") or {}).values():
            if record.get("available"):
                assert len(str(record["sha256"])) == 64
