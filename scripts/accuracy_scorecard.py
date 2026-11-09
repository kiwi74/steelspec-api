"""THE ACCURACY SCORECARD — print the source-backed accuracy report for the Selby Square set.

WHAT THIS PRINTS
================
For every value the Selby drawings STATE (with the source it was read from), whether the
extraction recorded exactly that value (AGREES), a different one (DISAGREES), nothing at all
(NOT_IN_CAPTURE), or whether the drawing fixes the value at all (UNRESOLVED). The counts are
COUNTS — not a grade — and the report is the same every time it is run against the same fixtures.

It is READ-ONLY: it reads the capture fixtures and the local catalogue and prints a report. It
writes nothing, calls no network, and touches no production data. The pytest file
`tests/test_real_world_accuracy_scorecard.py` is the GATE (it fails if a pinned value regresses);
this script is the REPORT a person reads.

Usage:
    .venv/bin/python scripts/accuracy_scorecard.py
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

# app.config reads its environment at import time; placeholders keep this runnable with no
# deployment configuration. Nothing here opens a database or calls a network.
os.environ.setdefault("SUPABASE_URL", "https://accuracy-scorecard.invalid")
os.environ.setdefault(
    "SUPABASE_SERVICE_ROLE_KEY",
    "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9."
    "eyJyb2xlIjoic2VydmljZV9yb2xlIiwiaXNzIjoic3VwYWJhc2UifQ.fake-scorecard-signature",
)

REPO = Path(__file__).resolve().parent.parent
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from app.accuracy import selby_set  # noqa: E402
from app.accuracy.scorecard import AGREES, STATUSES, evaluate  # noqa: E402


def main() -> int:
    pages = selby_set.selby_pages()
    card = evaluate(selby_set.SELBY_EXPECTATIONS, pages, selby_set.selby_matcher(),
                    selby_set.hole_resolver(pages))

    print("STEELSPEC ACCURACY SCORECARD — Selby Square (C1136)")
    print(f"  {card.summary()}")
    print("  (the counts are counts, not a grade; a DISAGREES is a finding to review)")
    print()

    for status in STATUSES:
        if status == AGREES:
            continue
        rows = card.of(status)
        if not rows:
            continue
        print(f"{status} ({len(rows)})")
        for outcome in rows:
            expectation = outcome.expectation
            where = f"p{expectation.page} {expectation.mark or '(page)'} · {expectation.field}"
            print(f"  {where}")
            print(f"      source  : {expectation.source}")
            print(f"      drawing : {expectation.expected!r}")
            print(f"      capture : {outcome.actual!r}")
            if outcome.note:
                print(f"      note    : {outcome.note}")
        print()

    print("Software success of this run is not engineering accuracy: the pytest file gates the "
          "pinned values; this report states where the drawing and the extraction differ.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
