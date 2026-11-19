"""Locate the authoritative Sarsfield source PDFs for the A006 design-source tests.

The source files are NOT part of the repository (they are the engineer's and architect's
originals). The registry records their content SHA-256, byte size and page count; a test
that wants to verify those facts against the real bytes has to be told where the files are.

Resolution order:

  1. `STEELSPEC_A006_SOURCE_ROOT` — an operator-supplied absolute directory.
  2. The known local locations used by this workstation, in a fixed order.

A test that needs the files must SKIP when they are absent, never fail and never substitute
a different document. This module resolves paths only; it reads no PDF bytes.
"""
from __future__ import annotations

import os
from pathlib import Path

from app.cad_engine.a006_source_registry import (
    DEFAULT_SOURCE_REGISTRY,
    STRUCTURAL_DESIGN_SOURCE_ID,
)
from tests.source_paths import sarsfield_candidates

ENV_VAR = "STEELSPEC_A006_SOURCE_ROOT"

#: Directories checked when the environment does not name one. They are candidates, not
#: identity: the registry's hash is what proves a file is the source.  The central test
#: resolver supplies the documented Sarsfield order (environment, sarsfield-source,
#: Documents/Blair docs).  It is called per resolution so a test that changes the
#: environment after import is still respected.
#: The directory the architectural construction plans live in, relative to the root.
_ARCHITECTURAL_DIR = "CONSTRUCTION PLANS"


def candidate_roots() -> tuple[Path, ...]:
    """Every root this environment may use, environment variable first, de-duplicated."""
    roots: list[Path] = []
    configured = os.environ.get(ENV_VAR)
    if configured and configured.strip():
        roots.append(Path(configured.strip()))
    roots.extend(sarsfield_candidates())
    seen: set[Path] = set()
    unique: list[Path] = []
    for root in roots:
        if root in seen:
            continue
        seen.add(root)
        unique.append(root)
    return tuple(unique)


def source_root() -> Path | None:
    """The first candidate root that holds the registered structural source, or None."""
    structural = DEFAULT_SOURCE_REGISTRY.by_id(STRUCTURAL_DESIGN_SOURCE_ID)
    if structural is None:  # pragma: no cover - the default registry is static
        return None
    for root in candidate_roots():
        if (root / structural.file_name).is_file():
            return root
    return None


def source_path(source) -> Path:
    """The real path for a registered source, or an intentionally absent path.

    A missing file resolves under `<first candidate>/<name>` so `Path.exists()` is False and
    a caller can skip. Nothing here falls back to another document.
    """
    root = source_root()
    if root is None:
        root = candidate_roots()[0]
    if source.role == "DESIGN_ARCHITECTURAL":
        return root / _ARCHITECTURAL_DIR / source.file_name
    return root / source.file_name


def source_paths() -> dict[str, Path]:
    """Every registered source id mapped to the path this environment would use."""
    return {
        source.source_id: source_path(source)
        for source in DEFAULT_SOURCE_REGISTRY.sources
    }


def sources_available() -> bool:
    """Whether every registered source file is present at the resolved root."""
    return all(path.is_file() for path in source_paths().values())


def design_sources_available() -> bool:
    """Whether the three AUTHORITATIVE design sources are present."""
    return all(
        path.is_file()
        for source, path in (
            (source, source_path(source))
            for source in DEFAULT_SOURCE_REGISTRY.design_sources
        )
    )
