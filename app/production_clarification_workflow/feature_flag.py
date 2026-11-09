"""M1.0 feature flag — internal clarification workflow.

The workflow is OFF unless the operator sets the variable to exactly ``1``. M1.0 exposes no
route or UI, so this flag is a second, independent guard for later wiring.
"""
from __future__ import annotations

import os

ENV_VAR = "STEELSPEC_M1_CLARIFICATION_WORKFLOW"


def workflow_enabled() -> bool:
    """True only for the exact opt-in value ``1``; absent/other values are OFF."""
    return os.environ.get(ENV_VAR, "0").strip() == "1"
