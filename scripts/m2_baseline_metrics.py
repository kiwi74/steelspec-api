"""Read-only M2.0 baseline metrics for the Sarsfield and A006 golden paths.

Run from the repository root:

    .venv/bin/python -m scripts.m2_baseline_metrics

The command prints a JSON baseline to stdout.  It never writes a repository
file; ``--out`` may be used to save the JSON elsewhere.  Missing inputs are
reported as ``available: false`` with a reason, never as zero counts.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.cad_engine.m2_baseline import (  # noqa: E402
    collect_baseline,
    collect_sarsfield_metrics,
)
from tests.source_paths import source_manifest  # noqa: E402
from tests.test_real_world_m8_package_model_integration import (  # noqa: E402
    _build_real,
)

DEFAULT_REPORTS_DIR = Path.home() / "Documents" / "steelspec-reports"
REGISTER = ("sarsfield-member-position-register-2026-11-09",
            "sarsfield-member-position-register-2026-11-09.json")
CLASSIFICATION = ("sarsfield-member-position-register-2026-11-09",
                  "sarsfield-member-end-classification-2026-11-11.json")
MANIFEST = ("sarsfield-package-pipeline-2026-11-12-from-reading-v3",
            "run-sheets/member-run-sheets-manifest.json")
ISSUES = ("sarsfield-package-pipeline-2026-11-12-from-reading-v3",
          "inputs/issues-list.json")
CONNECTION_ROWS = ("sarsfield-package-inputs-2026-11-10", "connection-rows.json")
PIPELINE_REPORT = ("sarsfield-package-pipeline-2026-11-12-from-reading-v3",
                   "pipeline-report.json")


def _load(reports_dir: Path, location: tuple[str, str]):
    path = reports_dir / location[0] / location[1]
    if not path.is_file():
        return None
    return json.loads(path.read_text(encoding="utf-8"))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Read-only M2.0 Sarsfield/A006 baseline metrics.")
    parser.add_argument(
        "--reports-dir", type=Path, default=DEFAULT_REPORTS_DIR,
        help="directory holding the Sarsfield report/pipeline inputs")
    parser.add_argument(
        "--out", type=Path, default=None,
        help="optional path for the JSON (never written by default)")
    args = parser.parse_args(argv)

    package = _build_real()
    sarsfield = collect_sarsfield_metrics(
        register=_load(args.reports_dir, REGISTER),
        classification=_load(args.reports_dir, CLASSIFICATION),
        deductions=None,
        manifest=_load(args.reports_dir, MANIFEST),
        issues=_load(args.reports_dir, ISSUES),
        connection_rows=_load(args.reports_dir, CONNECTION_ROWS),
        pipeline_report=_load(args.reports_dir, PIPELINE_REPORT),
    )
    baseline = collect_baseline(
        package,
        sarsfield=sarsfield,
        source_provenance=source_manifest(),
    )
    text = json.dumps(baseline, indent=1, sort_keys=True, ensure_ascii=False)
    if args.out is not None:
        args.out.write_text(text + "\n", encoding="utf-8")
    print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
