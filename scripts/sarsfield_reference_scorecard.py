"""THE SARSFIELD REFERENCE-BASELINE REPORT — print all 62 rows, with provenance.

WHAT THIS PRINTS
================
For every value the draughtsman's FABS/ASSY/structural sheets STATE (quoted with the page image it
was read from), whether the extraction recorded exactly that value (AGREES), a different one
(DISAGREES), nothing at all (NOT_IN_CAPTURE), or whether the drawing fixes the value at all
(UNRESOLVED). It also prints the revision-linkage record: the fabrication issue revision is
VERIFIED, while the structural-to-fabrication revision relationship is UNVERIFIED.

The report is deterministic: it reads the five capture fixtures and the reference expectations,
calls no model, opens no database, writes nothing. It is the human-readable form of
`app/accuracy/sarsfield_set.py`; the pytest file
`tests/test_real_world_sarsfield_extraction_corrections.py` freezes the counts.

A conflicted reference is never counted as a match. The three PL032 rows the earlier baseline
masked as AGREES are printed as DISAGREES below, with the drawing value, the capture value and the
image citation side by side.

Usage:
    .venv/bin/python scripts/sarsfield_reference_scorecard.py
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

# app.config reads its environment at import time; placeholders keep this runnable with no
# deployment configuration. Nothing here opens a database or calls a network.
os.environ.setdefault("SUPABASE_URL", "https://sarsfield-reference.invalid")
os.environ.setdefault(
    "SUPABASE_SERVICE_ROLE_KEY",
    "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9."
    "eyJyb2xlIjoic2VydmljZV9yb2xlIiwiaXNzIjoic3VwYWJhc2UifQ.fake-reference-signature",
)

REPO = Path(__file__).resolve().parent.parent
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from app.accuracy.scorecard import STATUSES  # noqa: E402
from app.accuracy.sarsfield_set import (  # noqa: E402
    FABRICATION_ISSUE_REVISION,
    STRUCTURAL_TO_FABRICATION_LINKAGE,
    sarsfield_scorecards,
)

#: The report's own plain-language names for the scorecard's closed status vocabulary. The
#: vocabulary is NOT renamed in the contract — this mapping is presentation only.
PLAIN = {
    "AGREES": "MATCH",
    "DISAGREES": "INCORRECT",
    "NOT_IN_CAPTURE": "MISSING",
    "UNRESOLVED": "UNVERIFIED",
}


def main() -> int:
    cards = sarsfield_scorecards()
    totals = {status: sum(card.counts[status] for card in cards.values()) for status in STATUSES}

    print("STEELSPEC DRAUGHTSMAN REFERENCE BASELINE — Sarsfield (60 Sarsfield Street)")
    print(f"  FABRICATION ISSUE REVISION: {FABRICATION_ISSUE_REVISION}"
          "  (FABS/ASSY rev 2, issued for fabrication 30-04-18; Transmittal Issue 1, 1/05/2018)")
    print(f"  STRUCTURAL-TO-FABRICATION LINKAGE: {STRUCTURAL_TO_FABRICATION_LINKAGE}"
          "  (no local register names the structural revision the rev 2 package derives from)")
    print()
    for status in STATUSES:
        print(f"  {PLAIN[status]:10} ({status:15}) {totals[status]:2}")
    print(f"  {'TOTAL':10} {'':15} {sum(totals.values()):2}")
    print("  (counts are counts, not a grade; a CONFLICTED reference is never a MATCH)")
    print()

    for document, card in cards.items():
        print(f"=== {document.upper()} — {card.checked} rows: {card.summary()}")
        for status in STATUSES:
            rows = card.of(status)
            if not rows:
                continue
            print(f"  {PLAIN[status]} ({status})")
            for outcome in rows:
                expectation = outcome.expectation
                where = (f"p{expectation.page} {expectation.mark or '(page)'} · "
                         f"{expectation.field}")
                print(f"    {where}")
                print(f"        drawing : {expectation.expected!r}")
                print(f"        capture : {outcome.actual!r}")
                print(f"        source  : {expectation.source}")
                if outcome.note:
                    print(f"        note    : {outcome.note}")
        print()

    print("Software success of this run is not engineering accuracy: a DISAGREES is a finding to "
          "review, and the fabrication-output check stays separate from structural design intent.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
