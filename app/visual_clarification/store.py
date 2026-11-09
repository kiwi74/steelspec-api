"""M1.56H10 — the local clarification store.

Clarifications are local data, not production tables. The store writes ONE
atomic JSON document per project under a directory OUTSIDE the repository
(default `~/.steelspec-h10`, override with `STEELSPEC_H10_STORE`). It never
uses Supabase, a migration, a bucket or the network.

The share-token plaintext is returned once, when it is issued. The store keeps
only its SHA-256. A token lookup hashes the presented value and compares
constant-time.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import tempfile
import threading
from pathlib import Path
from typing import Any

__all__ = ["Store", "DEFAULT_STORE_ROOT", "SCHEMA", "state_digest"]

SCHEMA = "steelspec-visual-clarification-state-1"
_REPO = Path(__file__).resolve().parents[2]
DEFAULT_STORE_ROOT = Path(os.environ.get(
    "STEELSPEC_H10_STORE", str(Path.home() / ".steelspec-h10")))


def _assert_outside_repo(root: Path) -> None:
    resolved = root.expanduser().resolve()
    repo = _REPO.resolve()
    if resolved == repo or repo in resolved.parents:
        raise ValueError(
            "the H10 store must live outside the repository; "
            f"{resolved} is inside {repo}")


def state_digest(state: dict[str, Any]) -> str:
    payload = json.dumps(state, sort_keys=True, separators=(",", ":"),
                         default=str).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


class Store:
    """One project's local state. Thread-safe within the process."""

    def __init__(self, project_id: str, root: str | Path | None = None) -> None:
        base = Path(root) if root is not None else DEFAULT_STORE_ROOT
        _assert_outside_repo(base)
        self.project_id = project_id
        self.root = base.expanduser().resolve() / project_id
        self.path = self.root / "state.json"
        self._lock = threading.RLock()

    def exists(self) -> bool:
        return self.path.exists()

    def load(self) -> dict[str, Any] | None:
        with self._lock:
            if not self.path.exists():
                return None
            try:
                data = json.loads(self.path.read_text(encoding="utf-8"))
            except (OSError, ValueError) as error:
                raise ValueError(f"the local clarification store is unreadable: {error}")
            if data.get("schema") != SCHEMA:
                raise ValueError(
                    f"unsupported local clarification schema {data.get('schema')!r}")
            recorded = data.get("digest")
            payload = dict(data)
            payload.pop("digest", None)
            if recorded and recorded != state_digest(payload):
                raise ValueError(
                    "the local clarification store failed its integrity digest; "
                    "it was not written by this milestone or it changed on disk")
            return data

    def save(self, state: dict[str, Any]) -> None:
        state = dict(state)
        state.pop("digest", None)
        state["schema"] = SCHEMA
        state["digest"] = state_digest(state)
        with self._lock:
            self.root.mkdir(parents=True, exist_ok=True, mode=0o700)
            try:
                os.chmod(self.root, 0o700)
            except OSError:
                pass
            payload = json.dumps(state, indent=2, sort_keys=True) + "\n"
            handle = tempfile.NamedTemporaryFile(
                mode="w", encoding="utf-8", dir=self.root,
                prefix=".state-", suffix=".tmp", delete=False)
            try:
                handle.write(payload)
                handle.flush()
                os.fsync(handle.fileno())
                handle.close()
                os.chmod(handle.name, 0o600)
                os.replace(handle.name, self.path)
            finally:
                if not handle.closed:
                    handle.close()
                try:
                    if os.path.exists(handle.name):
                        os.unlink(handle.name)
                except OSError:
                    pass

    def reset(self) -> None:
        with self._lock:
            if self.path.exists():
                self.path.unlink()

    # -- token helpers -----------------------------------------------------
    @staticmethod
    def token_hash(token: str) -> str:
        return hashlib.sha256(token.encode("utf-8")).hexdigest()

    @staticmethod
    def token_matches(token: str, stored_hash: str) -> bool:
        return hmac.compare_digest(
            Store.token_hash(token), str(stored_hash))
