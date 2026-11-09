"""THE TEST-PROCESS CREDENTIAL GUARD IS IN FORCE.

`tests/conftest.py` replaces the Supabase configuration before any test module or
application module is imported, unless the operator set
`STEELSPEC_ALLOW_PRODUCTION_TESTS=1`. These assertions prove the default posture, so a
future change to `.env` loading or pytest ordering cannot quietly reintroduce production
inheritance.

Under the explicit opt-in the guard is deliberately inactive, and this module skips: it
describes the DEFAULT run, not a live-credential run.
"""
from __future__ import annotations

import os

import pytest

from tests import conftest


def test_the_default_run_uses_the_inert_placeholder_endpoint():
    if os.environ.get(conftest.OPT_IN_VARIABLE) == "1":
        pytest.skip("operator explicitly opted in to live credentials")
    assert os.environ["SUPABASE_URL"] == conftest.PLACEHOLDER_URL
    assert ".invalid" in os.environ["SUPABASE_URL"]
    assert "supabase.co" not in os.environ["SUPABASE_URL"]


def test_the_default_run_carries_no_real_service_role_key():
    if os.environ.get(conftest.OPT_IN_VARIABLE) == "1":
        pytest.skip("operator explicitly opted in to live credentials")
    key = os.environ["SUPABASE_SERVICE_ROLE_KEY"]
    assert key == conftest.PLACEHOLDER_KEY
    assert "placeholder" in key
