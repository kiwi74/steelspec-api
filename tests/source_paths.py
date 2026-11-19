"""Central, read-only source resolver for the Sarsfield and Cecil golden paths.

Tests must never invent a source path or a hash.  This module resolves the real
local source files in a documented order, computes SHA-256 from the bytes on
disk, and gives tests one precise skip reason when a source is absent.

Resolution order
----------------
Sarsfield:
  1. ``STEELSPEC_SARSFIELD_SOURCES``
  2. legacy ``STEELSPEC_SARSFIELD_SOURCE_DIR``
  3. ``/Users/chad/sarsfield-source``
  4. ``/Users/chad/Documents/Blair docs/60 Sarsfield``

``sarsfield_source_dir()`` returns the first root that contains all five
required files.  ``sarsfield_path(name)`` resolves one file by searching every
root in order.  Consequently ``STEELSPEC_SARSFIELD_SOURCES`` is a per-file
fallback, **not a hard override**: if the configured root lacks one file but a
later root has it, that later file is used.  Tests that need strict isolation
must monkeypatch ``sarsfield_candidates`` (as ``tests/test_source_paths.py``
does) rather than rely on the environment variable alone.

Cecil:
  1. ``STEELSPEC_CECIL_SOURCES``
  2. ``/Users/chad/Documents/Blair docs``
and the existing pairing JSON at
``/Users/chad/Documents/steelspec-reports/cecil-road-design-vs-shop-2026-11-10/``
(overridable with ``STEELSPEC_CECIL_PAIRING_JSON``).

Nothing here copies, writes, renames or deletes a source.  A missing source is
reported as missing; it is never substituted.
"""
from __future__ import annotations

import hashlib
import os
from pathlib import Path
from typing import Mapping

__all__ = [
    "SARSFIELD_ENV",
    "SARSFIELD_LEGACY_ENV",
    "CECIL_ENV",
    "CECIL_PAIRING_ENV",
    "SARSFIELD_FILES",
    "CECIL_FILES",
    "CECIL_PAIRING_PATH",
    "MissingSource",
    "sarsfield_candidates",
    "sarsfield_source_dir",
    "sarsfield_path",
    "sarsfield_available",
    "sarsfield_missing_reason",
    "sarsfield_provenance",
    "cecil_candidates",
    "cecil_source_dir",
    "cecil_path",
    "cecil_pairing_path",
    "cecil_available",
    "cecil_missing_reason",
    "cecil_provenance",
    "file_provenance",
    "source_manifest",
]

SARSFIELD_ENV = "STEELSPEC_SARSFIELD_SOURCES"
SARSFIELD_LEGACY_ENV = "STEELSPEC_SARSFIELD_SOURCE_DIR"
CECIL_ENV = "STEELSPEC_CECIL_SOURCES"
CECIL_PAIRING_ENV = "STEELSPEC_CECIL_PAIRING_JSON"

SARSFIELD_FILES = (
    "ASSY.pdf",
    "FABS.pdf",
    "GA.pdf",
    "38958_60 Sarsfield Structural drawings.pdf",
    "PFC Connection Detail 30:5:18.pdf",
)
CECIL_FILES = (
    "36113_26 Cecil Road, Milford_COORDINATION.pdf",
    "36113_26 Cecil Road, Milford_DOCUMENT REGISTER.pdf",
)
CECIL_PAIRING_PATH = Path(
    "/Users/chad/Documents/steelspec-reports/"
    "cecil-road-design-vs-shop-2026-11-10/cecil-road-register-and-pairing.json")

#: Optional additional architectural source files used by some tests.  They live
#: under ``CONSTRUCTION PLANS/`` inside the Sarsfield root.
SARSFIELD_OPTIONAL_FILES = (
    "CONSTRUCTION PLANS/SAR16_construction_A1sheets_160318.pdf",
    "CONSTRUCTION PLANS/SAR16_construction_A3sheets_160318.pdf",
)


class MissingSource(FileNotFoundError):
    """A required golden-path source is absent; tests must skip, never pass."""


def _configured(env: str) -> Path | None:
    raw = os.environ.get(env)
    if raw is None or not raw.strip():
        return None
    return Path(raw.strip()).expanduser()


def _dedupe(paths: list[Path]) -> tuple[Path, ...]:
    seen: set[str] = set()
    out: list[Path] = []
    for path in paths:
        key = str(path)
        if key in seen:
            continue
        seen.add(key)
        out.append(path)
    return tuple(out)


def sarsfield_candidates() -> tuple[Path, ...]:
    """Every Sarsfield root this environment may use, in resolution order."""
    roots: list[Path] = []
    configured = _configured(SARSFIELD_ENV)
    if configured is not None:
        roots.append(configured)
    legacy = _configured(SARSFIELD_LEGACY_ENV)
    if legacy is not None:
        roots.append(legacy)
    roots.extend((
        Path("/Users/chad/sarsfield-source"),
        Path("/Users/chad/Documents/Blair docs/60 Sarsfield"),
    ))
    return _dedupe(roots)


def sarsfield_source_dir() -> Path | None:
    """The first candidate root that holds every required Sarsfield source."""
    for root in sarsfield_candidates():
        if all((root / name).is_file() for name in SARSFIELD_FILES):
            return root
    return None


def sarsfield_path(name: str) -> Path:
    """Resolve one Sarsfield file, falling back to the first candidate path.

    The fallback path is returned only so a caller can test ``is_file()`` and
    produce a precise skip.  It is never presented as an existing source.
    """
    for root in sarsfield_candidates():
        path = root / name
        if path.is_file():
            return path
    return sarsfield_candidates()[0] / name


def sarsfield_available() -> bool:
    return sarsfield_source_dir() is not None


def sarsfield_missing_reason() -> str:
    roots = ", ".join(str(root) for root in sarsfield_candidates())
    return (
        "the Sarsfield source PDFs are not present in any resolved root "
        f"({roots}); set {SARSFIELD_ENV} to the directory holding "
        f"{', '.join(SARSFIELD_FILES)}")


def _file_provenance(path: Path) -> dict[str, object]:
    if not path.is_file():
        return {
            "path": str(path),
            "available": False,
            "reason": "file not present",
        }
    payload = path.read_bytes()
    return {
        "path": str(path),
        "file_name": path.name,
        "available": True,
        "byte_size": len(payload),
        "sha256": hashlib.sha256(payload).hexdigest(),
    }


def file_provenance(path: str | Path) -> dict[str, object]:
    """SHA-256/size for an existing file; an explicit unavailable record otherwise."""
    return _file_provenance(Path(path))


def sarsfield_provenance() -> dict[str, object]:
    root = sarsfield_source_dir()
    if root is None:
        return {
            "available": False,
            "reason": sarsfield_missing_reason(),
            "candidates": [str(item) for item in sarsfield_candidates()],
            "files": {},
        }
    return {
        "available": True,
        "source_dir": str(root),
        "files": {
            name: file_provenance(root / name) for name in SARSFIELD_FILES
        },
    }


def cecil_candidates() -> tuple[Path, ...]:
    roots: list[Path] = []
    configured = _configured(CECIL_ENV)
    if configured is not None:
        roots.append(configured)
    roots.append(Path("/Users/chad/Documents/Blair docs"))
    return _dedupe(roots)


def cecil_source_dir() -> Path | None:
    for root in cecil_candidates():
        if all((root / name).is_file() for name in CECIL_FILES):
            return root
    return None


def cecil_path(name: str) -> Path:
    for root in cecil_candidates():
        path = root / name
        if path.is_file():
            return path
    return cecil_candidates()[0] / name


def cecil_pairing_path() -> Path:
    configured = _configured(CECIL_PAIRING_ENV)
    return configured if configured is not None else CECIL_PAIRING_PATH


def cecil_available() -> bool:
    return (
        cecil_source_dir() is not None
        and cecil_pairing_path().is_file()
    )


def cecil_missing_reason() -> str:
    roots = ", ".join(str(root) for root in cecil_candidates())
    missing = []
    if cecil_source_dir() is None:
        missing.append(
            f"Cecil PDFs not present in any resolved root ({roots})")
    if not cecil_pairing_path().is_file():
        missing.append(
            f"Cecil pairing JSON not present at {cecil_pairing_path()}")
    return "; ".join(missing) or "Cecil sources are available"


def cecil_provenance() -> dict[str, object]:
    root = cecil_source_dir()
    pairing = cecil_pairing_path()
    return {
        "available": cecil_available(),
        "source_dir": str(root) if root is not None else None,
        "candidates": [str(item) for item in cecil_candidates()],
        "files": (
            {name: file_provenance(root / name) for name in CECIL_FILES}
            if root is not None else {}
        ),
        "pairing_json": file_provenance(pairing),
        "reason": None if cecil_available() else cecil_missing_reason(),
    }


def source_manifest() -> dict[str, object]:
    """The provenance manifest used by the M2.0 baseline report."""
    return {
        "sarsfield": sarsfield_provenance(),
        "cecil": cecil_provenance(),
    }
