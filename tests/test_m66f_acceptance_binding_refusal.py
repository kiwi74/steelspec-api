"""M66H4 — acceptance refuses stale/unverifiable verification outcomes.

The binding check makes a stale decision FAILED and an absent current binding
NOT_VERIFIABLE. This test proves the existing production acceptance gate does not accept
either status; it is the downstream consumer of the verification result.
"""
from __future__ import annotations

import dataclasses
import os

os.environ.setdefault("SUPABASE_URL", "https://m66f-acceptance.test.supabase.co")
os.environ.setdefault("SUPABASE_SERVICE_ROLE_KEY", "placeholder-not-a-credential")
os.environ.setdefault("ANTHROPIC_API_KEY", "placeholder-not-a-credential")
os.environ.setdefault("ARTIFACT_WORKING_DIR", "/tmp/steelspec-artifacts")

from app.cad_engine.drawing_output_verification import (  # noqa: E402
    VERIFICATION_STATUS_FAILED,
    VERIFICATION_STATUS_NOT_VERIFIABLE,
)
from app.cad_engine.production_acceptance import (  # noqa: E402
    ACCEPTANCE_STATUS_NOT_ACCEPTED,
    accept_production_job,
)
from tests.test_production_acceptance import _with_record, _with_state  # noqa: E402
from tests.test_project_workflow import _full_sequence, _record  # noqa: E402

PACKAGE_ID = "RP-0001"


def test_acceptance_refuses_failed_and_not_verifiable(tmp_path):
    workflow = _full_sequence(tmp_path)[-1]
    record = _record(workflow, PACKAGE_ID)
    assert record.verification_result is not None

    for status in (VERIFICATION_STATUS_FAILED, VERIFICATION_STATUS_NOT_VERIFIABLE):
        result = dataclasses.replace(
            record.verification_result, verification_status=status)
        tampered = _with_record(
            workflow, PACKAGE_ID, verification_result=result)
        tampered = _with_state(
            tampered, PACKAGE_ID, verification_status=status)
        job = accept_production_job(tampered)
        assert job.status == ACCEPTANCE_STATUS_NOT_ACCEPTED, status
