"""TEST BOOTSTRAP — tests must not inherit deployment credentials by accident.

WHY THIS EXISTS
===============
`app/config.py` reads `SUPABASE_URL` and `SUPABASE_SERVICE_ROLE_KEY` from the process
environment at import time, and `app.supabase_client` builds a service-role client from
what it finds. A shell that has sourced the repository's `.env` — or a CI job that exports
deployment secrets — therefore makes every test that imports the application run against the
PRODUCTION project, silently. The test suite's own placeholders use `setdefault`, which
cannot help: by then the production values are already set.

pytest imports this file before it imports any test module, so replacing the two values
here happens before `app.config` can read them.

THE DEFAULT IS SAFE
===================
Unless the operator explicitly opts in, both values are replaced with inert placeholders:

    STEELSPEC_ALLOW_PRODUCTION_TESTS=1   run with the credentials the shell provides

The opt-in is required by Live tests (the suite's convention is `-k "not Live"` for the
normal run). Without it, a normal test run cannot reach a production Supabase endpoint, and
a test that genuinely needs the live catalogue fails loudly instead of passing by accident.
No credential is logged, copied or transmitted; the real values are simply dropped from the
test process's environment.

This file changes only the test process. It does not modify `.env`, `app/config.py`,
`app/supabase_client.py`, the deployment, or any database.
"""
from __future__ import annotations

import os

#: Set to exactly "1" to let the test process inherit the shell's Supabase configuration.
OPT_IN_VARIABLE = "STEELSPEC_ALLOW_PRODUCTION_TESTS"

#: RFC 2606 reserves `.invalid`, so this host can never resolve to a real endpoint. The key
#: is JWT-shaped but unsigned and grants nothing; the application's import-time reads only
#: require a non-empty string.
PLACEHOLDER_URL = "https://tests.invalid"
PLACEHOLDER_KEY = (
    "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9."
    "eyJyb2xlIjoic2VydmljZV9yb2xlIiwiaXNzIjoidGVzdHMuaW52YWxpZCJ9."
    "test-only-placeholder-not-a-credential"
)

if os.environ.get(OPT_IN_VARIABLE) != "1":
    os.environ["SUPABASE_URL"] = PLACEHOLDER_URL
    os.environ["SUPABASE_SERVICE_ROLE_KEY"] = PLACEHOLDER_KEY
