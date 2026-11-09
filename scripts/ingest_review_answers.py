"""Apply the answers from Blair's review page to the position register and end classification.

    python -m scripts.ingest_review_answers --answers answers.json --register register.json \\
        --classification classification.json --fabricator "Blair Ashton" --fabricator Blair --out-dir out/

Writes, into --out-dir:
  review-ingest-result.json      what was applied, ignored, referred to the engineer and left for a person
  register-after-answers.json    the register with confirmed, moved and excluded runs marked (input is not changed)
  classification-after-answers.json   end types for the engine (printed first, then fabricator answers, then confirmed rules)
  end-connection-deductions.json      only when the table was answered
  member-schedule-rows.json           member rows with cut lengths wherever both ends and both deductions exist

Nothing here approves anything.  Only people named with --fabricator are applied.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from app.cad_engine.end_connection_deductions import (
    empty_table,
    end_types_from_mapping,
    members_from_register,
    schedule_rows,
    table_from_mapping,
)
from app.cad_engine.review_answers_ingest import (
    answers_from_export,
    apply_position_actions,
    build_classification,
    ingest_answers,
)
from app.cad_engine.shop_issues_list import RoleList


def run(answers_raw, register, classification, fabricators, out_dir: Path) -> dict:
    out_dir.mkdir(parents=True, exist_ok=True)
    result = ingest_answers(answers_from_export(answers_raw), RoleList.of(*fabricators))
    updated = apply_position_actions(register, result.position_actions)
    merged = build_classification(register, classification, result)
    table = table_from_mapping(result.deduction_table) if result.deduction_table else empty_table()
    members = members_from_register(updated, end_types_from_mapping(merged))
    rows = schedule_rows(members, table)

    write = lambda name, data: (out_dir / name).write_text(json.dumps(data, indent=1, ensure_ascii=False))
    write("review-ingest-result.json", result.as_mapping())
    write("register-after-answers.json", updated)
    write("classification-after-answers.json", merged)
    if result.deduction_table:
        write("end-connection-deductions.json", result.deduction_table)
    write("member-schedule-rows.json", rows)
    with_cut = [r for r in rows if r.get("length_mm") is not None]
    return {"counts": result.counts, "clashes": merged.get("clashes", []), "warnings": result.warnings,
            "rows": len(rows), "rows_with_cut_length": len(with_cut)}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--answers", required=True)
    parser.add_argument("--register", required=True)
    parser.add_argument("--classification", required=True)
    parser.add_argument("--fabricator", action="append", required=True, help="name of a person on the fabricator role list")
    parser.add_argument("--out-dir", required=True)
    args = parser.parse_args()
    load = lambda p: json.loads(Path(p).read_text())
    print(json.dumps(run(load(args.answers), load(args.register), load(args.classification),
                         args.fabricator, Path(args.out_dir)), indent=1))


if __name__ == "__main__":
    main()
