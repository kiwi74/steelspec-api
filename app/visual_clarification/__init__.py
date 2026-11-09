"""M1.56H10 — visual assisted fabrication and project clarifications.

The package is additive. It reads the real Sarsfield evidence pack, composes
clarifications, records responses and updates a PRELIMINARY, review-only model.
It never writes production data, sends email, deploys, migrates a database or
grants fabrication authority.
"""
from app.visual_clarification.domain import SCHEMA, VERSION
from app.visual_clarification.evidence import EvidencePack
from app.visual_clarification.service import ClarificationService, ResponseResult
from app.visual_clarification.store import Store

__all__ = [
    "SCHEMA", "VERSION", "EvidencePack", "ClarificationService",
    "ResponseResult", "Store",
]
