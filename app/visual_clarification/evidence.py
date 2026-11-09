"""M1.56H10 — load and verify the real Sarsfield evidence pack.

The pack is DATA, not a second evidence system. It is a manifest of crops that
M1.56H5/H6/H9 already produced, each with the source document SHA-256, the
drawing/page/revision address and the crop SHA-256. This loader verifies the
bytes before any question can cite them, and it refuses a pack whose crop does
not hash to the manifest.

It reads local files only. It writes nothing.
"""
from __future__ import annotations

import hashlib
import json
import os
from collections.abc import Mapping, Sequence
from pathlib import Path

from app.visual_clarification.domain import (
    EvidenceRef,
    REFUSAL_EVIDENCE_PACK_INVALID,
    ClarificationRefused,
)

__all__ = [
    "SCHEMA",
    "DEFAULT_MANIFEST",
    "EvidencePack",
    "sha256_bytes",
    "sha256_file",
]

SCHEMA = "steelspec-visual-evidence-pack-1"
_REPO = Path(__file__).resolve().parents[2]
DEFAULT_MANIFEST = (_REPO / "artifacts" / "m156h10-visual-clarification" /
                    "manifest.json")

_REQUIRED_CROP_FIELDS = (
    "evidence_id", "caption", "role", "observation_id", "document_name",
    "source_id", "source_sha256", "drawing_number", "page_number", "revision",
    "location", "crop_sha256", "crop_file", "provenance_report",
)


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: str | Path, chunk: int = 1024 * 1024) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for block in iter(lambda: handle.read(chunk), b""):
            digest.update(block)
    return digest.hexdigest()


class EvidencePack:
    """One verified evidence pack. Construct with `load`."""

    def __init__(self, directory: Path, data: Mapping[str, object]) -> None:
        self.directory = directory
        self._data = data
        self.sources = dict(data.get("sources") or {})
        self.sheets = dict(data.get("sheets") or {})
        self.crops = tuple(data.get("crops") or ())
        self.project = dict(data.get("project") or {})
        self.statement = str(data.get("statement") or "")
        self._by_id = {str(row["evidence_id"]): row for row in self.crops}
        self._refs = {str(row["evidence_id"]): self._ref(row) for row in self.crops}
        if len(self._by_id) != len(self.crops):
            raise ClarificationRefused(
                REFUSAL_EVIDENCE_PACK_INVALID,
                "the evidence pack names the same evidence_id more than once.")

    # -- construction ------------------------------------------------------
    @classmethod
    def load(cls, path: str | Path | None = None,
             verify_external_sources: bool = False) -> "EvidencePack":
        manifest = Path(path) if path is not None else DEFAULT_MANIFEST
        try:
            data = json.loads(manifest.read_text(encoding="utf-8"))
        except (OSError, ValueError) as error:
            raise ClarificationRefused(
                REFUSAL_EVIDENCE_PACK_INVALID,
                f"the evidence manifest could not be read: {error}") from error
        if data.get("schema") != SCHEMA:
            raise ClarificationRefused(
                REFUSAL_EVIDENCE_PACK_INVALID,
                f"unsupported evidence pack schema {data.get('schema')!r}.")
        directory = manifest.parent
        pack = cls(directory, data)
        pack.verify()
        if verify_external_sources:
            pack.verify_external_sources()
        return pack

    # -- verification ------------------------------------------------------
    def verify(self) -> None:
        for row in self.crops:
            missing = [field for field in _REQUIRED_CROP_FIELDS if field not in row]
            if missing:
                raise ClarificationRefused(
                    REFUSAL_EVIDENCE_PACK_INVALID,
                    f"evidence {row.get('evidence_id')!r} is missing {missing}.")
            evidence_id = str(row["evidence_id"])
            source_id = str(row["source_id"])
            source = self.sources.get(source_id)
            if source is None:
                raise ClarificationRefused(
                    REFUSAL_EVIDENCE_PACK_INVALID,
                    f"evidence {evidence_id!r} names unknown source {source_id!r}.")
            if str(row["source_sha256"]) != str(source["sha256"]):
                raise ClarificationRefused(
                    REFUSAL_EVIDENCE_PACK_INVALID,
                    f"evidence {evidence_id!r} source SHA does not match its source.")
            path = self.crop_path(evidence_id)
            if not path.exists():
                raise ClarificationRefused(
                    REFUSAL_EVIDENCE_PACK_INVALID,
                    f"evidence {evidence_id!r} crop is missing: {path}.")
            actual = sha256_file(path)
            if actual != str(row["crop_sha256"]):
                raise ClarificationRefused(
                    REFUSAL_EVIDENCE_PACK_INVALID,
                    f"evidence {evidence_id!r} crop SHA {actual} does not match "
                    f"the manifest {row['crop_sha256']}.")

    def verify_external_sources(self) -> dict[str, str]:
        """Verify the registered PDFs when they are present.

        A missing source is NOT a failure: the pack's crops are already
        verified against the manifest. A present source whose bytes do not
        match the registered SHA IS a failure.
        """
        root = Path(os.environ.get(
            "STEELSPEC_SARSFIELD_SOURCE_DIR",
            "/Users/chad/Downloads/Blair docs/60 Sarsfield"))
        checked: dict[str, str] = {}
        for source_id, source in self.sources.items():
            name = str(source.get("document_name") or "")
            candidates = [
                root / name,
                root / "CONSTRUCTION PLANS" / name,
            ]
            for candidate in candidates:
                if candidate.exists():
                    actual = sha256_file(candidate)
                    if actual != str(source["sha256"]):
                        raise ClarificationRefused(
                            REFUSAL_EVIDENCE_PACK_INVALID,
                            f"source {source_id!r} at {candidate} hashes to {actual}, "
                            f"not the registered {source['sha256']}.")
                    checked[source_id] = str(candidate)
                    break
        return checked

    # -- access ------------------------------------------------------------
    def crop_path(self, evidence_id: str) -> Path:
        row = self._by_id.get(evidence_id)
        if row is None:
            raise ClarificationRefused(
                REFUSAL_EVIDENCE_PACK_INVALID,
                f"the pack holds no evidence {evidence_id!r}.")
        relative = Path(str(row["crop_file"]))
        if relative.is_absolute() or ".." in relative.parts:
            raise ClarificationRefused(
                REFUSAL_EVIDENCE_PACK_INVALID,
                f"evidence {evidence_id!r} has an unsafe crop path.")
        path = (self.directory / relative).resolve()
        root = (self.directory / "crops").resolve()
        if root not in path.parents and path != root:
            raise ClarificationRefused(
                REFUSAL_EVIDENCE_PACK_INVALID,
                f"evidence {evidence_id!r} resolves outside the crops directory.")
        return path

    def crop_bytes(self, evidence_id: str) -> bytes:
        path = self.crop_path(evidence_id)
        data = path.read_bytes()
        if sha256_bytes(data) != str(self._by_id[evidence_id]["crop_sha256"]):
            raise ClarificationRefused(
                REFUSAL_EVIDENCE_PACK_INVALID,
                f"evidence {evidence_id!r} changed after verification.")
        return data

    def ref(self, evidence_id: str) -> EvidenceRef:
        ref = self._refs.get(evidence_id)
        if ref is None:
            raise ClarificationRefused(
                REFUSAL_EVIDENCE_PACK_INVALID,
                f"the pack holds no evidence {evidence_id!r}.")
        return ref

    def refs(self, evidence_ids: Sequence[str]) -> tuple[EvidenceRef, ...]:
        return tuple(self.ref(evidence_id) for evidence_id in evidence_ids)

    def ids(self) -> tuple[str, ...]:
        return tuple(row["evidence_id"] for row in self.crops)

    # -- internal ----------------------------------------------------------
    def _ref(self, row: Mapping[str, object]) -> EvidenceRef:
        region = row.get("region")
        pixel_rect = row.get("pixel_rect")
        return EvidenceRef(
            evidence_id=str(row["evidence_id"]),
            caption=str(row["caption"]),
            role=str(row["role"]),
            observation_id=str(row["observation_id"]),
            field_name=row.get("field_name"),
            observed_value=row.get("observed_value"),
            document_name=str(row["document_name"]),
            source_id=str(row["source_id"]),
            source_sha256=str(row["source_sha256"]),
            drawing_number=str(row["drawing_number"]),
            page_number=int(row["page_number"]),
            revision=str(row["revision"]),
            view_reference=row.get("view_reference"),
            location=str(row["location"]),
            scope_limitation=row.get("scope_limitation"),
            region=tuple(float(value) for value in region) if region else None,
            pixel_rect=tuple(int(value) for value in pixel_rect) if pixel_rect else None,
            crop_sha256=str(row["crop_sha256"]),
            crop_file=str(row["crop_file"]),
            authority=row.get("authority"),
            evidence_classification=row.get("evidence_classification"),
            provenance_report=str(row["provenance_report"]),
            notes=tuple(row.get("notes") or ()),
        )
