"""Rebuild the Sarsfield package with every opt-in M2 sheet, and record what it was built from.

    python -m scripts.regenerate_sarsfield_package --reports-dir ~/Documents/steelspec-reports --out-dir out/

Runs scripts/run_package_pipeline.py on the pinned Sarsfield inputs with --canonical-ids,
--assembly-schedule, --cutting-list, --release-status, --schedule-totals and --member-information.
It supplies no approvals, no revisions beyond the generated first issue, no design notes, no deductions
and no placement evidence, so every sheet stays NOT FOR FABRICATION.

Writes reproducibility.json beside package.pdf: the SHA-256 of every input file and of the text of every
package page.  Two builds from the same inputs and code must give the same page hashes.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

ISSUE_DATE = "2026-11-12"          # the date the pinned inputs were read; fixed so a rebuild is repeatable
PROJECT_ID = "38958 60 Sarsfield Street"
PACKAGE_ID = "SS-38958-DRAFT"
OPT_IN_FLAGS = ("--canonical-ids", "--assembly-schedule", "--cutting-list", "--release-status",
                "--schedule-totals", "--member-information")
DESIGN_PACKAGE = "tests.test_real_world_m8_package_model_integration:_build_real"


def pinned_inputs(reports: Path) -> dict[str, Path]:
    reg = reports / "sarsfield-member-position-register-2026-11-09"
    new, old = reports / "sarsfield-package-inputs-2026-11-12", reports / "sarsfield-package-inputs-2026-11-10"
    return {
        "register": reg / "sarsfield-member-position-register-2026-11-09.json",
        "classification": reg / "sarsfield-member-end-classification-2026-11-11.json",
        "connection_rows": new / "connection-rows-s401-s402-2026-11-12.json",
        "connection_corrections": new / "reading-interpretation-2026-11-12.json",
        "register_overlay": old / "register-overlay-2026-11-11.json",
        "slopes": old / "slope-readings-2026-11-11.json",
        "observations": old / "observations.json",
        "prior_issues": reports / "sarsfield-package-pipeline-2026-11-12-from-reading-v3" / "inputs" / "issues-list.json",
        "library_store": reports / "shop-library-2026-11-10" / "shop-library.json",
    }


def pipeline_command(inputs: dict[str, Path], out_dir: Path, flags=OPT_IN_FLAGS) -> list[str]:
    return [sys.executable, "-W", "ignore", "-m", "scripts.run_package_pipeline",
            "--register", str(inputs["register"]), "--classification", str(inputs["classification"]),
            "--connection-rows", str(inputs["connection_rows"]),
            "--connection-corrections", str(inputs["connection_corrections"]),
            "--register-overlay", str(inputs["register_overlay"]), "--slopes", str(inputs["slopes"]),
            "--observations", str(inputs["observations"]), "--observations-source", "sarsfield-package",
            "--prior-issues", str(inputs["prior_issues"]),
            "--shop", "Urban Fabrication", "--library-store", str(inputs["library_store"]),
            "--design-package", DESIGN_PACKAGE, "--out-dir", str(out_dir),
            "--project-id", PROJECT_ID, "--package-id", PACKAGE_ID, "--date", ISSUE_DATE, *flags]


def sha256_file(path: Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def page_text_hashes(pdf: Path) -> list[str]:
    import pymupdf
    with pymupdf.open(str(pdf)) as doc:
        return [hashlib.sha256(page.get_text().encode("utf-8")).hexdigest() for page in doc]


_BAD_TEXT = (
    (r"\{'|\[\{|\}\]", "a raw dict or list is printed"),
    (r"\bNone\b", "the word None is printed"),
    (r"\bnan\b|\binf\b", "nan or inf is printed"),
    (r"<[A-Za-z_]+ object", "a Python object is printed"),
    (r"READY FOR FABRICATION|APPROVED FOR CONSTRUCTION|FOR CONSTRUCTION", "a fabrication or construction claim is printed"),
)


def verify_package(pdf: Path) -> list[str]:
    """Problems found in the printed package; an empty list means none.

    Every page must carry the NOT FOR FABRICATION banner, and no page may print a raw Python value or claim
    that the package is ready.  This is a check on the rendered text only: it is not the A006 package
    coherence audit, which reads a different artifact layout.
    """
    import pymupdf
    import re
    problems: list[str] = []
    with pymupdf.open(str(pdf)) as doc:
        for number, page in enumerate(doc, start=1):
            text = page.get_text()
            if "NOT FOR FABRICATION" not in text:
                problems.append(f"page {number}: no NOT FOR FABRICATION banner")
            problems += [f"page {number}: {why}" for pattern, why in _BAD_TEXT if re.search(pattern, text)]
    return problems


def build_record(inputs: dict[str, Path], pdf: Path) -> dict:
    hashes = page_text_hashes(pdf)
    return {"inputs": {name: {"path": str(p), "sha256": sha256_file(p)} for name, p in sorted(inputs.items())},
            "flags": list(OPT_IN_FLAGS), "issue_date": ISSUE_DATE, "pages": len(hashes),
            "page_text_sha256": hashes}


def finish(inputs: dict[str, Path], out_dir: Path) -> int:
    """Write reproducibility.json for a built package; 1 when the printed package has problems."""
    record = build_record(inputs, out_dir / "package.pdf")
    record["problems"] = verify_package(out_dir / "package.pdf")
    (out_dir / "reproducibility.json").write_text(json.dumps(record, indent=1))
    print(f"wrote {out_dir / 'reproducibility.json'}: {record['pages']} pages, {len(record['problems'])} problems")
    return 1 if record["problems"] else 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--reports-dir", required=True, type=Path)
    ap.add_argument("--out-dir", required=True, type=Path)
    a = ap.parse_args(argv)
    inputs = pinned_inputs(a.reports_dir)
    missing = [f"{k}: {v}" for k, v in inputs.items() if not v.is_file()]
    if missing:
        print("missing pinned inputs:\n  " + "\n  ".join(missing), file=sys.stderr)
        return 2
    env = {**os.environ, "PYTHONPATH": os.getcwd()}
    done = subprocess.run(pipeline_command(inputs, a.out_dir), env=env)
    if done.returncode:
        return done.returncode
    return finish(inputs, a.out_dir)


if __name__ == "__main__":
    raise SystemExit(main())
