"""Connection rows for the package from a detail-sheet reading (see scripts/read_detail_sheet.py).

    python -m scripts.rows_from_reading --reading reading.json --sheet S401 --reader "claude-opus-5-5" \\
        --read-on 2026-11-11 --out rows.json [--assume-holes]

Every row is marked MODEL_READING_UNCONFIRMED and says CONFIRM.  --assume-holes fills a bolt's hole from practice
rule R1 (flagged ASSUMED); screws, chemsets and anchors are left NOT ESTABLISHED.  The rows are then used like any
other: ``run_package_pipeline --connection-rows rows.json [--connection-corrections interpretation.json]``.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ.setdefault("SUPABASE_URL", "https://practice.test.supabase.co")
os.environ.setdefault("SUPABASE_SERVICE_ROLE_KEY", "practice-placeholder-not-a-credential")

from app.drawing_reading.detail_sheet_reader import assume_holes, reading_to_rows  # noqa: E402


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--reading", required=True)
    ap.add_argument("--sheet", required=True)
    ap.add_argument("--reader", required=True)
    ap.add_argument("--read-on", required=True)
    ap.add_argument("--assume-holes", action="store_true")
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    rows = reading_to_rows(json.loads(Path(a.reading).read_text()), sheet=a.sheet, reader=a.reader, read_on=a.read_on)
    filled = 0
    if a.assume_holes:
        from app.cad_engine.detailer_practice import R1_R2_R3_R4_R9_PROFILE
        filled = assume_holes(rows, R1_R2_R3_R4_R9_PROFILE)
    Path(a.out).write_text(json.dumps(rows, indent=1))
    print({k: len(v) for k, v in rows.items()}, "holes assumed:", filled)


if __name__ == "__main__":
    main()
