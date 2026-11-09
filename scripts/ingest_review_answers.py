"""Apply the answers from Blair's review page to the position register and end classification.

    python -m scripts.ingest_review_answers --answers answers.json --register register.json \\
        --classification classification.json --fabricator "Blair Ashton" --fabricator Blair --out-dir out/

Writes, into --out-dir:
  review-ingest-result.json      what was applied, ignored, referred to the engineer and left for a person
  register-after-answers.json    the register with confirmed, moved and excluded runs marked (input is not changed)
  classification-after-answers.json   end types for the engine (printed first, then fabricator answers, then confirmed rules)
  end-connection-deductions.json      only when the table was answered
  member-schedule-rows.json           member rows with cut lengths wherever both ends and both deductions exist
  engineer-queries.json / .txt        the questions passed to the engineer, numbered, with the page's wording (--questions)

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
from app.cad_engine import shop_library_store
from app.cad_engine.engineer_queries import build_engineer_queries
from app.cad_engine.review_answers_ingest import apply_library_confirmations
from app.cad_engine.shop_issues_list import RoleList


def run(answers_raw, register, classification, fabricators, out_dir: Path, *, shop: str | None = None,
        library_store: Path | None = None, questions: dict | None = None, job: str = "") -> dict:
    out_dir.mkdir(parents=True, exist_ok=True)
    roles = RoleList.of(*fabricators)
    superseded: list[dict] = []
    result = ingest_answers(answers_from_export(answers_raw, roles, superseded), roles)
    result.ignored.extend(superseded)
    result.counts["ignored"] = len(result.ignored)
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
    queries = build_engineer_queries(result.referrals, questions, job=job)
    write("engineer-queries.json", queries)
    (out_dir / "engineer-queries.txt").write_text(queries["text"] + "\n")
    with_cut = [r for r in rows if r.get("length_mm") is not None]
    summary = {"counts": result.counts, "engineer_queries": len(queries["items"]), "clashes": merged.get("clashes", []), "warnings": result.warnings,
               "rows": len(rows), "rows_with_cut_length": len(with_cut)}
    if library_store is not None and shop:
        store = shop_library_store.load_store(library_store)
        summary["library"] = apply_library_confirmations(
            store, shop, result.library_confirmations, RoleList.of(*fabricators))
        shop_library_store.save_store(store, library_store)
    elif result.library_confirmations:
        summary["library"] = "not applied: give --shop and --library-store to store these shop-practice answers"
    return summary


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--answers", required=True)
    parser.add_argument("--register", required=True)
    parser.add_argument("--classification", required=True)
    parser.add_argument("--fabricator", action="append", required=True, help="name of a person on the fabricator role list")
    parser.add_argument("--out-dir", required=True)
    parser.add_argument("--shop", help="shop whose practice the answers describe (with --library-store)")
    parser.add_argument("--questions", help="JSON {question id: {title, ask, why}} exported from the review page, for the engineer list")
    parser.add_argument("--job", default="", help="job label for the engineer list heading")
    parser.add_argument("--library-store", help="stored shop library JSON to update with the shop-practice answers")
    args = parser.parse_args()
    load = lambda p: json.loads(Path(p).read_text())
    print(json.dumps(run(load(args.answers), load(args.register), load(args.classification),
                         args.fabricator, Path(args.out_dir),
                         shop=args.shop, library_store=Path(args.library_store) if args.library_store else None,
                         questions=load(args.questions) if args.questions else None, job=args.job), indent=1))


if __name__ == "__main__":
    main()
