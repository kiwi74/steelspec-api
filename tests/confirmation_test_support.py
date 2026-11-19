"""Test-only synthetic authority helpers for M2.0.1 confirmation tests.

This module lives under ``tests/`` and is never imported by application code.
It imports the module-private seal helpers solely so tests can exercise a
*valid* confirmation through an explicitly synthetic path.  Production code
must use ``app.cad_engine.human_decision.confirmation_from_decision()``; a
hand-built ``ConfirmationRecord`` or ``ProjectRoleVerification`` stays invalid.

Nothing here represents a real person or a real project-role authority.
"""
from __future__ import annotations

from typing import Any

from app.cad_engine.evidence_vocabulary import (
    ConfirmationRecord,
    _seal_confirmation,
)
from app.cad_engine.human_decision import (
    ProjectRoleVerification,
    _seal_verification,
)

__all__ = [
    "synthetic_confirmation",
    "trusted_project_role_verification",
]


def synthetic_confirmation(**overrides: Any) -> ConfirmationRecord:
    """Build a synthetic but structurally valid confirmation for tests."""
    values: dict[str, Any] = dict(
        field="bolt_grade",
        value="8.8/S",
        confirmed_by="SYNTHETIC TEST ENGINEER",
        role="ENGINEER",
        confirmed_on="2026-11-13",
        source_reference="S401 rev E page 12, detail 24/S101",
        project_id="P-SYNTHETIC",
        entity_id="P1",
        authority_reference="SYNTHETIC-TEST-ROLE-1",
        authority_verified=True,
        authority_basis="SYNTHETIC_TEST_PROJECT_ROLE_VERIFICATION",
        identity_status="AUTHENTICATED_WORKSPACE_MEMBER",
        note="SYNTHETIC_TEST_FIXTURE — not a real authority record",
    )
    seal = overrides.pop("_authority_token", "SEAL")
    values.update(overrides)
    record = ConfirmationRecord(**values)
    if seal is None:
        return record
    # Sealed for exactly this content; editing any field afterwards un-trusts it.
    return _seal_confirmation(record)


def trusted_project_role_verification(
    **overrides: Any,
) -> ProjectRoleVerification:
    """Build a synthetic verification carrying the private authority token."""
    values: dict[str, Any] = dict(
        verified=True,
        project_id="P-SYNTHETIC",
        user_id="eng-1",
        role="ENGINEER",
        authority_reference="SYNTHETIC-TEST-ROLE-1",
        verification_basis="SYNTHETIC_TEST_PROJECT_ROLE_VERIFICATION",
        blocking_reasons=(),
    )
    seal = overrides.pop("authority_token", "SEAL")
    values.update(overrides)
    verification = ProjectRoleVerification(**values)
    if not values.get("verified") or seal is None:
        return verification
    return _seal_verification(verification)
