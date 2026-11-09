"""A plain list of the questions a fabricator passed to the engineer, ready to send.

The review page lets the fabricator answer "Not sure, ask the engineer".  Those answers arrive as ``referrals``
from ``review_answers_ingest``.  This turns them into one numbered list: what was asked, why it matters, who
passed it on and when, and any note they added.  It states no answer, proposes nothing and approves nothing; the
engineer's reply is a separate input.
"""
from __future__ import annotations

from typing import Any, Iterable, Mapping

_FOOT = ("These questions come from the fabricator's review of the drawing set. SteelSpec has not answered them "
         "and has not changed any printed value. Please reply against the numbers below.")


def build_engineer_queries(referrals: Iterable[Mapping[str, Any]], questions: Mapping[str, Mapping[str, Any]] | None = None,
                           *, job: str = "", issue_date: str = "") -> dict[str, Any]:
    """``questions`` maps a question id to its page text (``title``, ``ask``, ``why``); missing ids fall back to the title recorded with the answer."""
    questions = questions or {}
    items: list[dict[str, Any]] = []
    seen: set[str] = set()
    for ref in referrals:
        qid = str(ref.get("qid"))
        if qid in seen:
            continue
        seen.add(qid)
        page = questions.get(qid) or {}
        items.append({"n": len(items) + 1, "qid": qid, "title": page.get("title") or ref.get("title") or qid,
                      "ask": page.get("ask") or "", "why": page.get("why") or "",
                      "passed_on_by": ref.get("by") or "", "passed_on": ref.get("on") or "",
                      "note": ref.get("note") or "", "text_from_page": bool(page.get("ask"))})
    return {"job": job, "issue_date": issue_date, "items": items, "text": _render(items, job, issue_date)}


def _render(items: list[dict[str, Any]], job: str, issue_date: str) -> str:
    head = ["QUERIES FOR THE ENGINEER" + (f" - {job}" if job else "") + (f" - {issue_date}" if issue_date else "")]
    if not items:
        return "\n".join(head + ["", "No questions have been passed to the engineer.", "", _FOOT])
    lines = head + [""]
    for it in items:
        lines.append(f"{it['n']}. {it['title']}")
        if it["ask"]:
            lines.append(f"   {it['ask']}")
        if it["why"]:
            lines.append(f"   Why it matters: {it['why']}")
        if it["note"]:
            lines.append(f"   Fabricator's note: {it['note']}")
        who = " on ".join(x for x in (it["passed_on_by"], it["passed_on"]) if x)
        if who:
            lines.append(f"   Passed on by {who}")
        lines.append("")
    lines.append(_FOOT)
    return "\n".join(lines)
