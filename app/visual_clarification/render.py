"""M1.56H10 — the visual clarification UI.

Server-rendered HTML with an embedded stylesheet. No external assets and no
frontend runtime. The page is built around the actual source crop, the exact
source address, one question, and one-click answers.

Everything this module prints comes from the domain/service records. It makes
no engineering decision, computes no status and never turns a fabricator or
designer response into an approval.
"""
from __future__ import annotations

import html
from collections.abc import Mapping, Sequence
from typing import Any

from app.visual_clarification.domain import (
    APPROVAL_NOT_AN_APPROVAL,
    AUTHORITY_CONFLICTED,
    AUTHORITY_ENGINEER_CONFIRMATION,
    AUTHORITY_FABRICATOR_INTERPRETATION,
    CATEGORY_LABELS,
    Clarification,
    ComponentState,
    DecisionRecord,
    EvidenceRef,
    ROLE_LABELS,
    ResponseOption,
    STATUS_ACCEPTED,
    STATUS_CLOSED,
    STATUS_DRAFT,
    STATUS_LABELS,
    STATUS_READY_TO_SEND,
    STATUS_REJECTED,
    STATUS_REVIEW_REQUIRED,
    STATUS_ROUTED_TO_ENGINEER,
    STATUS_SENT,
    STATUS_SUPERSEDED,
    STATUS_VIEWED,
    authority_label,
    readiness_label,
    response_kind_label,
)
from app.visual_clarification.model import component_snapshot

__all__ = [
    "render_project", "render_question", "render_receipt", "render_sent",
    "render_history", "render_composer", "render_error", "render_share",
    "render_share_receipt", "render_share_closed", "render_decision_index",
]

CSS = """
:root{
  --paper:#f3efe7; --paper-2:#ebe5da; --card:#fffdf9; --ink:#1c1d1b;
  --muted:#6b675f; --line:#d7d0c4; --line-2:#bdb4a5;
  --oxide:#a83a22; --oxide-soft:#f4e1da; --steel:#245d70; --steel-soft:#e1edf1;
  --green:#2e6b4e; --green-soft:#e1efe6; --amber:#9a6513; --amber-soft:#f6ecd5;
  --shadow:0 1px 2px rgba(24,22,18,.06),0 8px 24px rgba(24,22,18,.06);
  --radius:6px;
}
*{box-sizing:border-box}
html,body{margin:0;padding:0}
body{background:var(--paper);color:var(--ink);font:16px/1.5 -apple-system,BlinkMacSystemFont,"Segoe UI",Helvetica,Arial,sans-serif;-webkit-font-smoothing:antialiased}
a{color:var(--steel);text-decoration:none}
a:hover{text-decoration:underline}
.wrap{max-width:1180px;margin:0 auto;padding:0 22px}
header.top{background:#161917;color:#f6f2ea;border-bottom:3px solid var(--oxide)}
header.top .wrap{display:flex;align-items:center;justify-content:space-between;gap:20px;padding-top:18px;padding-bottom:18px;flex-wrap:wrap}
.brand{display:flex;align-items:baseline;gap:12px;flex-wrap:wrap}
.brand .name{font-size:20px;font-weight:750;letter-spacing:.02em}
.brand .sub{font-size:13px;color:#b9b3a7}
.topnav{display:flex;gap:18px;font-size:14px;flex-wrap:wrap}
.topnav a{color:#e8e2d7}
main{padding:28px 0 70px}
.hero{display:flex;justify-content:space-between;gap:24px;align-items:flex-end;flex-wrap:wrap;margin-bottom:20px}
.hero h1{font-size:30px;line-height:1.15;margin:0 0 6px;letter-spacing:-.02em}
.hero p{margin:0;color:var(--muted);max-width:720px}
.stats{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:12px;margin:18px 0 26px}
.stat{background:var(--card);border:1px solid var(--line);border-radius:var(--radius);padding:14px 16px;box-shadow:var(--shadow)}
.stat .n{font-size:30px;font-weight:750;line-height:1;letter-spacing:-.03em}
.stat .l{font-size:12px;text-transform:uppercase;letter-spacing:.08em;color:var(--muted);margin-top:7px}
.stat.danger .n{color:var(--oxide)}
.stat.good .n{color:var(--green)}
.grid{display:grid;grid-template-columns:minmax(0,1.55fr) minmax(300px,.85fr);gap:22px;align-items:start}
.card{background:var(--card);border:1px solid var(--line);border-radius:var(--radius);box-shadow:var(--shadow);padding:22px;margin-bottom:20px}
.card h2{font-size:19px;margin:0 0 6px;letter-spacing:-.01em}
.card h3{font-size:15px;margin:20px 0 8px;text-transform:uppercase;letter-spacing:.07em;color:var(--muted)}
.card p{margin:0 0 12px}
.kicker{font-size:12px;font-weight:700;letter-spacing:.1em;text-transform:uppercase;color:var(--oxide)}
.chips{display:flex;gap:8px;flex-wrap:wrap;margin:10px 0 14px}
.chip{display:inline-flex;align-items:center;gap:6px;border:1px solid var(--line-2);background:var(--paper-2);color:var(--ink);border-radius:999px;padding:3px 10px;font-size:12px;font-weight:650;letter-spacing:.02em}
.chip.oxide{background:var(--oxide-soft);border-color:#dfb9ad;color:#7c2a17}
.chip.steel{background:var(--steel-soft);border-color:#b8d2db;color:#194857}
.chip.green{background:var(--green-soft);border-color:#b9d7c7;color:#24543d}
.chip.amber{background:var(--amber-soft);border-color:#e2cfa6;color:#7a4f0d}
.chip.red{background:#f6dedd;border-color:#dfb4b1;color:#7d2620}
.chip.ghost{background:transparent}
.question{font-size:25px;line-height:1.32;font-weight:730;letter-spacing:-.015em;margin:8px 0 14px}
.lede{font-size:16px;color:#3c3a35}
.muted{color:var(--muted)}
.small{font-size:13px}
.tiny{font-size:11.5px}
.mono{font-family:ui-monospace,SFMono-Regular,Menlo,Consolas,monospace;font-size:12px}
.evidence-grid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:14px;margin:14px 0 6px}
.evidence{background:#111;border:1px solid #000;border-radius:5px;overflow:hidden;margin:0}
.evidence .frame{position:relative;background:#fff;padding:10px;min-height:150px;display:flex;align-items:center;justify-content:center}
.evidence img{max-width:100%;max-height:290px;display:block;image-rendering:auto}
.evidence .mark{position:absolute;inset:6px;border:2px solid var(--oxide);pointer-events:none}
.evidence .mark span{position:absolute;top:-2px;left:-2px;background:var(--oxide);color:#fff;font-size:10px;font-weight:800;letter-spacing:.08em;padding:2px 7px;text-transform:uppercase}
.evidence figcaption{background:#171a18;color:#ece6da;padding:9px 11px;font-size:12px;line-height:1.35}
.evidence figcaption b{display:block;font-size:12.5px;color:#fff;margin-bottom:2px}
.evidence figcaption .addr{color:#b9b3a7;font-size:11.5px}
.evidence.side{grid-column:span 1}
.evidence.wide{grid-column:1/-1}
.note{background:var(--paper-2);border-left:4px solid var(--line-2);padding:12px 14px;border-radius:0 4px 4px 0;margin:12px 0}
.note.steel{border-left-color:var(--steel);background:var(--steel-soft)}
.note.amber{border-left-color:var(--amber);background:var(--amber-soft)}
.note.oxide{border-left-color:var(--oxide);background:var(--oxide-soft)}
.note.green{border-left-color:var(--green);background:var(--green-soft)}
.note b{display:block;margin-bottom:3px;font-size:13px;letter-spacing:.02em}
.options{display:grid;gap:10px;margin:14px 0}
.opt{display:flex;align-items:center;justify-content:space-between;gap:16px;width:100%;text-align:left;background:#fff;border:1px solid var(--line-2);border-radius:5px;padding:14px 16px;cursor:pointer;font:inherit;color:inherit;transition:border-color .12s,transform .12s,box-shadow .12s}
.opt:hover{border-color:var(--steel);transform:translateY(-1px);box-shadow:0 6px 16px rgba(24,22,18,.08)}
.opt:active{transform:translateY(0)}
.opt .opt-main{display:flex;flex-direction:column;gap:2px;min-width:0}
.opt .opt-label{font-weight:700;font-size:16px}
.opt .opt-desc{color:var(--muted);font-size:13px}
.opt .kind{flex:0 0 auto;font-size:10.5px;font-weight:800;letter-spacing:.08em;text-transform:uppercase;color:var(--muted);border:1px solid var(--line);border-radius:999px;padding:3px 8px;white-space:nowrap}
.opt.confirm{border-left:5px solid var(--green)}
.opt.alternative{border-left:5px solid var(--steel)}
.opt.refer{border-left:5px solid var(--amber);background:#fffdf6}
.opt.conflict{border-left:5px solid var(--oxide);background:#fff8f6}
.opt.reject{border-left:5px solid #7d2620}
.opt .warn{display:block;color:#8a2b1b;font-size:12.5px;margin-top:4px;font-weight:600}
textarea,input[type=text]{width:100%;border:1px solid var(--line-2);border-radius:4px;padding:10px 12px;font:inherit;background:#fff;color:var(--ink)}
textarea{min-height:82px;resize:vertical}
label.field{display:block;margin:12px 0 5px;font-size:12px;font-weight:750;letter-spacing:.06em;text-transform:uppercase;color:var(--muted)}
.actions{display:flex;gap:10px;flex-wrap:wrap;margin-top:14px;align-items:center}
.btn{display:inline-flex;align-items:center;justify-content:center;gap:8px;border:1px solid var(--line-2);background:#fff;color:var(--ink);border-radius:4px;padding:10px 15px;font:inherit;font-weight:700;cursor:pointer}
.btn.primary{background:var(--ink);color:#fff;border-color:var(--ink)}
.btn.oxide{background:var(--oxide);color:#fff;border-color:var(--oxide)}
.btn.small{padding:7px 11px;font-size:13px}
.btn:hover{filter:brightness(.97);text-decoration:none}
table{width:100%;border-collapse:collapse}
th,td{text-align:left;vertical-align:top;padding:9px 10px;border-bottom:1px solid var(--line)}
th{font-size:11px;text-transform:uppercase;letter-spacing:.07em;color:var(--muted);font-weight:800}
td{font-size:13.5px}
tr:last-child td{border-bottom:0}
.check{display:inline-block;width:8px;height:8px;border-radius:50%;margin-right:6px}
.check.RESOLVED{background:var(--green)}
.check.PENDING{background:var(--amber)}
.check.BLOCKED{background:var(--oxide)}
.check.NOT_APPLICABLE{background:var(--line-2)}
.comp{margin:0 0 14px;padding:0 0 14px;border-bottom:1px solid var(--line)}
.comp:last-child{border-bottom:0;margin-bottom:0;padding-bottom:0}
.comp .row{display:flex;justify-content:space-between;gap:10px;align-items:baseline;flex-wrap:wrap}
.comp .markname{font-weight:800}
.comp .sec{font-size:12.5px;color:var(--muted)}
.bar{height:6px;background:var(--paper-2);border-radius:999px;overflow:hidden;margin:7px 0}
.bar i{display:block;height:100%;background:var(--steel)}
.list{list-style:none;margin:0;padding:0}
.list li{padding:11px 0;border-bottom:1px solid var(--line);display:flex;justify-content:space-between;gap:12px;align-items:flex-start}
.list li:last-child{border-bottom:0}
.timeline{list-style:none;margin:0;padding:0}
.timeline li{position:relative;padding:0 0 18px 22px;border-left:2px solid var(--line)}
.timeline li:before{content:"";position:absolute;left:-6px;top:2px;width:10px;height:10px;border-radius:50%;background:var(--steel);border:2px solid var(--card)}
.timeline .when{font-size:11.5px;color:var(--muted);letter-spacing:.02em}
.timeline .what{font-weight:700;margin:2px 0}
.receipt-banner{background:#161917;color:#fff;border-radius:6px;padding:20px 22px;margin-bottom:20px;border-left:6px solid var(--green)}
.receipt-banner.conflict{border-left-color:var(--oxide)}
.receipt-banner h1{margin:0 0 4px;font-size:26px;letter-spacing:-.02em}
.receipt-banner p{margin:0;color:#cfc8bc}
.delta{display:grid;grid-template-columns:1fr 36px 1fr;gap:10px;align-items:stretch;margin:12px 0}
.delta .box{background:var(--paper-2);border:1px solid var(--line);border-radius:5px;padding:12px}
.delta .arrow{display:flex;align-items:center;justify-content:center;font-weight:800;color:var(--muted)}
.delta .val{font-weight:750;margin-top:4px;word-break:break-word}
.footer{margin-top:30px;color:var(--muted);font-size:12px;line-height:1.6}
.share-header{background:#1d2b30;color:#fff;border-bottom:4px solid var(--amber)}
.share-header .wrap{padding-top:16px;padding-bottom:16px;display:flex;justify-content:space-between;gap:16px;align-items:center;flex-wrap:wrap}
.share-header .name{font-size:17px;font-weight:800}
.share-header .meta{font-size:12.5px;color:#c9d6da}
.error-code{font-family:ui-monospace,SFMono-Regular,Menlo,Consolas,monospace;background:#161917;color:#ffd9cf;padding:14px 16px;border-radius:5px;font-size:14px;margin:12px 0}
details{border:1px solid var(--line);border-radius:5px;padding:10px 12px;background:var(--paper-2);margin:10px 0}
summary{cursor:pointer;font-weight:700;font-size:13.5px}
details p,details ul{font-size:13.5px;margin:8px 0 0}
@media (max-width:900px){.grid{grid-template-columns:1fr}.stats{grid-template-columns:repeat(2,1fr)}.evidence-grid{grid-template-columns:1fr}.delta{grid-template-columns:1fr}.delta .arrow{justify-content:flex-start;padding:2px 0}}
@media (max-width:560px){.wrap{padding:0 16px}.hero h1{font-size:24px}.question{font-size:21px}.stat .n{font-size:24px}.opt{align-items:flex-start;flex-direction:column}.opt .kind{white-space:normal}.evidence img{max-height:220px}}
"""


def esc(value: Any) -> str:
    return html.escape("" if value is None else str(value), quote=True)


_VALUE_LABELS = {
    "SAME_CONTINUOUS_MEMBER": "Same continuous member",
    "SEPARATE_MEMBERS": "Separate members",
    "CONTINUOUS_ACROSS_VOID": "Continuous across the void",
    "INTERRUPTED_AT_VOID": "Interrupted at the void",
    "DETAIL_70_SECONDARY_ST1": "Detail 70 — secondary internal stair",
    "DETAIL_73_MAIN_ST1": "Detail 73 — main internal stair",
    "OTHER_INTERNAL_STAIR": "Other internal stair",
    "ENGINEER_PROVIDED_DESIGN_BASIS": "Engineer provided design basis",
    "ARCHITECTURAL_250PFC_CONFIRMED_BY_ENGINEER":
        "Architectural 250PFC note confirmed by engineer",
    "ST2_EXTERIOR": "ST2 — exterior stair",
    "B14_INTERNAL": "B14 — internal stair",
    "OTHER_LOCATION": "Other location",
}


def value_label(value: Any) -> str:
    if value is None or value == "":
        return "Missing"
    return _VALUE_LABELS.get(str(value), str(value))


def _chip(text: str, kind: str = "") -> str:
    return f'<span class="chip {esc(kind)}">{esc(text)}</span>'


def _status_kind(status: str) -> str:
    return {
        STATUS_DRAFT: "ghost",
        STATUS_SENT: "steel",
        STATUS_VIEWED: "steel",
        STATUS_ACCEPTED: "green",
        STATUS_REJECTED: "red",
        STATUS_REVIEW_REQUIRED: "amber",
        STATUS_ROUTED_TO_ENGINEER: "amber",
        STATUS_SUPERSEDED: "red",
    }.get(status, "")


def _authority_kind(authority: str) -> str:
    if authority == AUTHORITY_CONFLICTED:
        return "red"
    if authority == AUTHORITY_ENGINEER_CONFIRMATION:
        return "steel"
    if authority == AUTHORITY_FABRICATOR_INTERPRETATION:
        return "amber"
    return "ghost"


def _nav(active: str = "") -> str:
    return (
        '<div class="topnav">'
        '<a href="/">Review queue</a>'
        '<a href="/compose">Composer</a>'
        '<a href="/history">Decision history</a>'
        '<a href="/health">Health</a>'
        "</div>")


def base(title: str, body: str, *, nav: bool = True,
         header_note: str = "Local review workspace — no production writes") -> str:
    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{esc(title)}</title>
<style>{CSS}</style>
</head>
<body>
<header class="top">
  <div class="wrap">
    <div class="brand">
      <span class="name">SteelSpec</span>
      <span class="sub">Visual assisted fabrication &amp; project clarifications</span>
    </div>
    {_nav() if nav else f'<div class="sub">{esc(header_note)}</div>'}
  </div>
</header>
<main><div class="wrap">{body}</div></main>
</body>
</html>"""


def _source_line(ref: EvidenceRef) -> str:
    return (f"{ref.drawing_number} rev {ref.revision} · page {ref.page_number} · "
            f"{ref.document_name}")


def evidence_card(ref: EvidenceRef, image_url: str, wide: bool = False) -> str:
    role = " wide" if wide else ""
    observed = ""
    if ref.observed_value:
        observed = (f'<div class="tiny" style="color:#cfc8bc;margin-top:4px">'
                    f'Printed: {esc(ref.observed_value)}</div>')
    limitation = ""
    if ref.scope_limitation:
        limitation = (f'<div class="tiny" style="color:#e5b9a9;margin-top:4px">'
                      f'{esc(ref.scope_limitation)}</div>')
    if ref.role == "PAGE_CONTEXT":
        mark = "Plan context — no key located"
    elif ref.role == "PLAN_CONTEXT":
        mark = "Plan context"
    else:
        mark = "Printed evidence"
    return f"""<figure class="evidence{role}">
  <div class="frame">
    <img src="{esc(image_url)}" alt="{esc(ref.caption)}" loading="lazy">
    <div class="mark"><span>{esc(mark)}</span></div>
  </div>
  <figcaption>
    <b>{esc(ref.caption)}</b>
    <div class="addr">{esc(_source_line(ref))}</div>
    <div class="addr">{esc(ref.location)}</div>
    {observed}{limitation}
    <div class="mono" style="color:#8f968f;margin-top:5px">crop SHA {esc(ref.crop_sha256[:16])}… · source SHA {esc(ref.source_sha256[:16])}…</div>
  </figcaption>
</figure>"""


def _evidence_grid(evidence: Sequence[EvidenceRef], urls: Mapping[str, str]) -> str:
    if not evidence:
        return ""
    cards = []
    for index, ref in enumerate(evidence):
        wide = index == 0 and len(evidence) == 1
        cards.append(evidence_card(ref, urls[ref.evidence_id], wide=wide))
    return f'<div class="evidence-grid">{"".join(cards)}</div>'


def _options(clarification: Clarification, action: str,
             respondent_role: str | None = None) -> str:
    buttons = []
    options = clarification.options
    if respondent_role == "ENGINEER":
        # The question is already with an engineer; an option that routes it
        # back to an engineer would only create a loop.
        options = tuple(
            option for option in options
            if not option.is_not_sure and option.refers_to_role != "ENGINEER")
    for option in options:
        classes = ["opt"]
        if option.conflicts_with_evidence:
            classes.append("conflict")
        elif option.is_not_sure or option.response_kind == "REFER_TO_ENGINEER":
            classes.append("refer")
        elif option.response_kind == "CONFIRM":
            classes.append("confirm")
        elif option.response_kind == "SELECT_ALTERNATIVE":
            classes.append("alternative")
        elif option.response_kind == "REJECT_PROPOSED_INTERPRETATION":
            classes.append("reject")
        warning = (f'<span class="warn">{esc(option.warning)}</span>'
                   if option.warning else "")
        required = ('<span class="warn">A written comment is required for this '
                    'answer.</span>' if option.requires_free_text else "")
        suggested = ('<span class="kind" style="border-color:#9dc3ae;color:#24543d">'
                     'SteelSpec suggestion — not preselected</span>'
                     if option.suggested else "")
        buttons.append(f"""<button class="{esc(' '.join(classes))}" type="submit"
          name="option_id" value="{esc(option.option_id)}">
          <span class="opt-main">
            <span class="opt-label">{esc(option.label)}</span>
            <span class="opt-desc">{esc(option.description)}</span>
            {warning}{required}
          </span>
          <span style="display:flex;gap:6px;align-items:center;flex-wrap:wrap">
            {suggested}<span class="kind">{esc(response_kind_label(option.response_kind))}</span>
          </span>
        </button>""")
    return f"""<form method="post" action="{esc(action)}" class="options" autocomplete="off">
      {''.join(buttons)}
      <label class="field" for="free_text">Comment / annotation (optional unless the answer says otherwise)</label>
      <textarea id="free_text" name="free_text" placeholder="Add what you saw, a dimension, or a note for the record. A comment never replaces the selected answer."></textarea>
      <label class="field" for="respondent_name">Your name (optional)</label>
      <input type="text" id="respondent_name" name="respondent_name" placeholder="Recorded as an unverified share-link holder if left blank">
      <div class="actions">
        <span class="small muted">One click records the answer and updates the preliminary model.</span>
      </div>
    </form>"""


def _question_card(clarification: Clarification, evidence: Sequence[EvidenceRef],
                   urls: Mapping[str, str], form_action: str,
                   show_owner_actions: bool = True,
                   token: str | None = None,
                   respondent_role: str | None = None) -> str:
    category = CATEGORY_LABELS.get(clarification.category, clarification.category)
    role = ROLE_LABELS.get(clarification.intended_role, clarification.intended_role)
    notice_role = respondent_role or clarification.intended_role
    if notice_role == "FABRICATOR":
        authority_notice = (
            "This is a fabricator's physical interpretation. It is not a "
            "structural design decision, not an engineer confirmation and not "
            "an approval.")
    elif notice_role == "ENGINEER":
        authority_notice = (
            "This is an engineer confirmation or clarification. It is not a "
            "formal engineering approval and does not release fabrication.")
    elif notice_role == "DESIGNER":
        authority_notice = (
            "This is a designer/architect clarification. It is not a formal "
            "engineering approval and does not release fabrication.")
    else:
        authority_notice = (
            "This is a clarification. It is not a formal engineering approval "
            "and does not release fabrication.")
    history_link = (
        f'<a class="btn small" href="/clarifications/{esc(clarification.clarification_id)}">'
        'Decision history</a>' if show_owner_actions else "")
    owner_actions = ""
    if show_owner_actions:
        send = ""
        if clarification.status in (STATUS_DRAFT,):
            send = (f'<form method="post" action="/clarifications/{esc(clarification.clarification_id)}/send" style="display:inline">'
                    '<button class="btn small" type="submit">Create local share link</button></form>')
        if clarification.status == STATUS_SENT:
            send = (f'<form method="post" action="/clarifications/{esc(clarification.clarification_id)}/reissue" style="display:inline">'
                    '<button class="btn small" type="submit">Re-issue link</button></form>')
        owner_actions = f'<div class="actions">{send}{history_link}</div>'
    return f"""<article class="card">
  <div class="chips">
    {_chip(category, "oxide")}
    {_chip("For " + role, "steel")}
    {_chip(STATUS_LABELS.get(clarification.status, clarification.status), _status_kind(clarification.status))}
    {_chip("Not an approval", "amber")}
  </div>
  <div class="kicker">{esc(clarification.component)}</div>
  <h2 class="question">{esc(clarification.question)}</h2>
  <p class="lede">{esc(clarification.why)}</p>
  <h3>Source evidence</h3>
  {_evidence_grid(evidence, urls)}
  <h3>What SteelSpec already knows</h3>
  <div class="note steel"><b>SteelSpec interpretation — AI reading, not confirmation</b>{esc(clarification.interpretation)}</div>
  <h3>What is needed</h3>
  <p>{esc(clarification.information_needed)}</p>
  <h3>Why it matters</h3>
  <p>{esc(clarification.downstream_impact)}</p>
  <div class="note amber"><b>Authority boundary</b>{esc(authority_notice)}</div>
  {_options(clarification, form_action, respondent_role=notice_role)}
  {owner_actions}
</article>"""


def render_project(overview: Mapping[str, Any], current: Clarification | None,
                   current_evidence: Sequence[EvidenceRef],
                   urls: Mapping[str, str]) -> str:
    project = overview["project"]
    stats = f"""<div class="stats">
  <div class="stat"><div class="n">{overview['open_count']}</div><div class="l">Open questions</div></div>
  <div class="stat"><div class="n">{overview['awaiting_fabricator']}</div><div class="l">Awaiting fabricator</div></div>
  <div class="stat"><div class="n">{overview['awaiting_engineer']}</div><div class="l">Awaiting engineer</div></div>
  <div class="stat danger"><div class="n">{overview['fabrication_released']}</div><div class="l">Released for fabrication</div></div>
</div>"""
    question = ""
    if current is not None:
        question = _question_card(
            current, current_evidence, urls,
            f"/review/{current.clarification_id}/respond",
            respondent_role=current.intended_role)
    else:
        question = ('<article class="card"><h2>No question is waiting on you</h2>'
                    '<p class="muted">The remaining clarifications are with a '
                    'recipient or need review. Open the clarification record to '
                    'copy or re-issue a link, or route a preserved conflict to an '
                    'engineer. Fabrication release is still 0.</p></article>')
    comps = []
    for component in overview["components"]:
        pct = (100 * component["checks_resolved"] / component["checks_total"]
               if component["checks_total"] else 0)
        conflicts = ""
        if component["conflicts"]:
            conflicts = "".join(_chip("CONFLICTED", "red") for _ in component["conflicts"])
        comps.append(f"""<div class="comp">
  <div class="row">
    <div><span class="markname">{esc(component['mark'])}</span> <span class="sec">— {esc(component['label'])}</span></div>
    {_chip(component['readiness_label'], 'amber' if 'AWAITING' in component['readiness'] else ('red' if component['readiness']=='CONFLICTED' else 'steel'))}
  </div>
  <div class="small muted">{esc(component['section'] or 'No section')} · section authority: {esc(authority_label(component['section_authority']))}</div>
  <div class="bar"><i style="width:{pct:.0f}%"></i></div>
  <div class="tiny muted">{component['checks_resolved']} of {component['checks_total']} checks resolved. {esc('; '.join(component['blockers'][:4]))}</div>
  <div class="chips" style="margin:7px 0 0">{conflicts}{_chip('NOT RELEASED', 'red')}</div>
</div>""")
    clarifications = "".join(
        f"""<li><div><a href="/clarifications/{esc(item['clarification_id'])}">
        {esc(item['title'])}</a>
        <div class="tiny muted">{esc(item['intended_role_label'])} · {esc(item['status_label'])}</div></div>
        {_chip(item['status_label'], _status_kind(item['status']))}</li>"""
        for item in overview["clarifications"])
    resolved = "".join(
        f"""<li><div><b>{esc(item['item_id'])}</b><div class="small muted">{esc(item['statement'])}</div>
        <div class="tiny muted">Method: {esc(item['method'])}</div></div>
        <div style="text-align:right"><div class="tiny" style="color:var(--green);font-weight:800;letter-spacing:.06em">NO QUESTION NEEDED</div>
        <div class="tiny muted">{esc(authority_label(item['authority']))}</div></div></li>"""
        for item in overview["resolved_items"])
    body = f"""
<div class="hero">
  <div>
    <div class="kicker">Project clarifications</div>
    <h1>{esc(project['name'])}</h1>
    <p>Job {esc(project['job_number'])}. SteelSpec has prepared the questions the evidence cannot answer. Answer one at a time; every answer is recorded against the drawing it came from.</p>
  </div>
  <div class="chips">
    {_chip('Local demonstration', 'ghost')}
    {_chip('No production writes', 'ghost')}
    {_chip('Fabrication release 0', 'red')}
  </div>
</div>
{stats}
<div class="grid">
  <div>{question}</div>
  <div>
    <article class="card">
      <h2>Preliminary model</h2>
      <p class="small muted">{esc(overview['statement'])}</p>
      {''.join(comps)}
    </article>
    <article class="card">
      <h2>Resolved without asking</h2>
      <ul class="list">{resolved}</ul>
    </article>
    <article class="card">
      <h2>Clarification record</h2>
      <ul class="list">{clarifications}</ul>
    </article>
  </div>
</div>
<div class="footer">
  <b>What this screen is.</b> A local, server-rendered review workspace over the real
  Sarsfield evidence pack. It writes only to a local JSON store outside the repository.
  It does not email, deploy, migrate, release fabrication or grant engineering approval.
  Every question is linked to the exact source crop, page, revision and SHA-256.
</div>"""
    return base(f"{project['name']} — clarifications", body)


def render_question(clarification: Clarification,
                    evidence: Sequence[EvidenceRef],
                    urls: Mapping[str, str],
                    decisions: Sequence[DecisionRecord] = ()) -> str:
    card = _question_card(clarification, evidence, urls,
                          f"/review/{clarification.clarification_id}/respond",
                          respondent_role=clarification.intended_role)
    history = ""
    if decisions:
        history = ('<article class="card"><h2>Recorded responses</h2>'
                   + "".join(_decision_block(decision) for decision in decisions)
                   + "</article>")
    body = f"""
<div class="hero"><div>
  <div class="kicker">Question {esc(clarification.clarification_id)}</div>
  <h1>{esc(clarification.component)} — one question at a time</h1>
  <p>Read the evidence, choose one answer, and add a comment only if it helps the next person.</p>
</div></div>
{card}{history}"""
    return base(f"{clarification.clarification_id} — {clarification.component}", body)


def _decision_block(decision: DecisionRecord) -> str:
    evidence = "".join(
        f'<li><span class="mono">{esc(item["evidence_id"])}</span> — '
        f'{esc(item["drawing_number"])} rev {esc(item["revision"])} p'
        f'{esc(item["page_number"])}; crop {esc(str(item["crop_sha256"])[:16])}…</li>'
        for item in decision.evidence_snapshot)
    return f"""<div class="comp">
  <div class="chips">{_chip(decision.decision_id, 'ghost')}
    {_chip(f"{authority_label(decision.authority_state)} · {decision.authority_state}", _authority_kind(decision.authority_state))}
    {_chip("Approval: " + decision.approval_status, 'amber')}</div>
  <div><b>{esc(decision.chosen_option_label)}</b> ({esc(response_kind_label(decision.response_kind))})</div>
  <div class="small muted">By {esc(decision.respondent_role.lower())} · {esc(decision.identity_status)} · {esc(decision.decision_time)}</div>
  {f'<p class="small">“{esc(decision.free_text)}”</p>' if decision.free_text else ''}
  <details><summary>Evidence snapshot and source address</summary>
    <ul class="small">{evidence}</ul>
    <p class="tiny muted">Source document {esc(decision.source_document)} · SHA {esc(decision.source_sha256)} · revision {esc(decision.revision)}</p>
  </details>
</div>"""


def render_receipt(result, clarification: Clarification,
                   evidence: Sequence[EvidenceRef], urls: Mapping[str, str],
                   *, owner: bool = True) -> str:
    decision = result.decision
    conflict = result.conflict
    before = result.model_before.get("facts", {}) if isinstance(result.model_before, Mapping) else {}
    after = result.model_after.get("facts", {}) if isinstance(result.model_after, Mapping) else {}
    changed = []
    for fact_id in sorted(set(before) | set(after)):
        old = before.get(fact_id, {})
        new = after.get(fact_id, {})
        if old.get("value") != new.get("value") or old.get("authority") != new.get("authority"):
            changed.append(f"""<div class="delta">
  <div class="box"><div class="tiny muted">BEFORE · {esc(fact_id)}</div>
    <div class="val">{esc(value_label(old.get('value')))}</div>
    <div class="mono tiny muted">{esc(old.get('value') if old.get('value') is not None else 'MISSING')}</div>
    <div class="tiny muted">{esc(authority_label(old.get('authority') or 'MISSING'))}</div></div>
  <div class="arrow">→</div>
  <div class="box"><div class="tiny muted">AFTER · {esc(fact_id)}</div>
    <div class="val">{esc(value_label(new.get('value')))}</div>
    <div class="mono tiny muted">{esc(new.get('value') if new.get('value') is not None else 'MISSING')}</div>
    <div class="tiny muted">{esc(authority_label(new.get('authority') or 'MISSING'))}</div></div>
</div>""")
    if not changed:
        changed.append('<p class="muted">No model fact changed. The response and its evidence are recorded in the history.</p>')
    checks = "".join(
        f'<li><span class="check {esc(state)}"></span>{esc(check_id)} — {esc(state.lower())}</li>'
        for check_id, state in sorted(after.get("checks", {}).items()))
    next_link = ""
    if result.next_clarification_id and owner:
        next_link = (f'<a class="btn primary" href="/review/{esc(result.next_clarification_id)}">'
                     'Next question →</a>')
    share_link = ""
    if result.share_path and owner:
        share_link = (f'<div class="note amber"><b>Routed to {esc(ROLE_LABELS.get(result.clarification.intended_role, result.clarification.intended_role))}</b>'
                      f'Share this local link: <a href="{esc(result.share_path)}">{esc(result.share_path)}</a>. '
                      'No email was sent. The earlier link was revoked.</div>')
    history_link = (f'<a class="btn" href="/clarifications/{esc(clarification.clarification_id)}">'
                    'Open decision history</a>' if owner else "")
    escalate = ""
    if owner and clarification.status == STATUS_REVIEW_REQUIRED:
        escalate = (
            f'<form method="post" action="/clarifications/{esc(clarification.clarification_id)}/escalate" style="display:inline">'
            '<input type="hidden" name="reason" value="Preserved conflict requires engineer review.">'
            '<button class="btn oxide" type="submit">Route to engineer</button></form>')
    banner_class = "conflict" if conflict else ""
    title = "Conflict preserved — review required" if conflict else "Response recorded"
    subtitle = (
        "The answer disagrees with printed evidence. Both values are preserved and "
        "nothing was applied to the model." if conflict else
        "The preliminary model has been updated. This is not an engineering approval "
        "and fabrication remains blocked.")
    body = f"""
<div class="receipt-banner {banner_class}">
  <h1>{esc(title)}</h1>
  <p>{esc(subtitle)}</p>
</div>
<div class="grid">
  <div>
    <article class="card">
      <h2>{esc(decision.chosen_option_label)}</h2>
      <div class="chips">
        {_chip("Recorded by " + decision.respondent_role.lower(), 'steel')}
        {_chip(f"{authority_label(decision.authority_state)} · {decision.authority_state}", _authority_kind(decision.authority_state))}
        {_chip("Approval: " + decision.approval_status, 'amber')}
        {_chip("Fab authority: " + decision.fabrication_authority, 'red')}
      </div>
      <p class="small muted">Identity: {esc(decision.identity_status)} · {esc(decision.decision_time)}</p>
      {f'<div class="note"><b>Comment</b>{esc(decision.free_text)}</div>' if decision.free_text else ''}
      <h3>What changed in the preliminary model</h3>
      {''.join(changed)}
      {share_link}
      <div class="actions">{next_link}{escalate}{history_link}</div>
    </article>
    <article class="card">
      <h2>Checks after the response</h2>
      <ul class="list">{checks or '<li>No checks.</li>'}</ul>
      <p class="tiny muted">A resolved check is not an approval. The fabrication-release check is always blocked without formal engineering approval.</p>
    </article>
  </div>
  <div>
    <article class="card">
      <h2>Evidence behind this decision</h2>
      {_evidence_grid(evidence, urls)}
      <p class="tiny muted">Decision {esc(decision.decision_id)} · clarification {esc(decision.clarification_id)} · source {esc(decision.source_document)} · SHA {esc(decision.source_sha256)}</p>
    </article>
  </div>
</div>"""
    return base(f"{decision.decision_id} — response recorded", body)


def render_sent(clarification: Clarification, share_path: str,
                expires_at: str | None = None) -> str:
    body = f"""
<div class="hero"><div>
  <div class="kicker">Local share link issued</div>
  <h1>{esc(clarification.component)} — ready for the {esc(ROLE_LABELS.get(clarification.intended_role, clarification.intended_role).lower())}</h1>
  <p>No email or external message was sent. This local link is the whole delivery.</p>
</div></div>
<article class="card">
  <h2>Share this link</h2>
  <p class="mono" style="background:var(--paper-2);padding:12px;border-radius:4px;word-break:break-all">
    <a href="{esc(share_path)}">{esc(share_path)}</a>
  </p>
  <div class="chips">{_chip("One clarification only", 'steel')}{_chip("Role: " + ROLE_LABELS.get(clarification.intended_role, clarification.intended_role), 'steel')}{_chip("No account required", 'ghost')}</div>
  <p class="small muted">The link can view and respond to this one clarification. It cannot see another question, the project, or the local store. {esc(expires_at or '')}</p>
  <div class="actions">
    <a class="btn primary" href="{esc(share_path)}">Open the share view</a>
    <a class="btn" href="/clarifications/{esc(clarification.clarification_id)}">Decision history</a>
    <a class="btn" href="/">Back to the queue</a>
  </div>
</article>"""
    return base("Share link issued", body)


def render_share(clarification: Clarification, evidence: Sequence[EvidenceRef],
                 urls: Mapping[str, str], role: str, token: str,
                 recipient_label: str = "", expires_at: str = "",
                 decisions: Sequence[DecisionRecord] = ()) -> str:
    # The current lifecycle state decides whether the link is open. A referral
    # decision is part of the history, but the question has moved to a new
    # respondent and must remain answerable through the new link.
    if clarification.status in (STATUS_ACCEPTED, STATUS_REJECTED,
                                STATUS_REVIEW_REQUIRED, STATUS_SUPERSEDED,
                                STATUS_CLOSED):
        return render_share_closed(clarification, evidence, urls, role, token,
                                   decisions)
    card = _question_card(
        clarification, evidence, urls,
        f"/share/{token}/respond", show_owner_actions=False,
        respondent_role=role)
    body = f"""
<div class="hero"><div>
  <div class="kicker">Shared clarification · {esc(clarification.project_id)}</div>
  <h1>{esc(clarification.component)} — a question from SteelSpec</h1>
  <p>The evidence below is from the actual Sarsfield drawing set. SteelSpec has done the reading; your answer resolves only this question.</p>
</div></div>
{card}
<div class="footer">
  <b>This link.</b> Role {esc(ROLE_LABELS.get(role, role))}
  {esc(('· prepared for ' + recipient_label) if recipient_label else '')}
  {esc(('· expires ' + expires_at) if expires_at else '')}.
  It is scoped to this one clarification and cannot be used on another. Identity is
  recorded as unverified; the response is an interpretation or clarification, never an approval.
</div>"""
    return base(f"Shared clarification — {clarification.component}", body, nav=False,
                header_note="Shared clarification — one question, one link")


def render_share_receipt(result, clarification: Clarification,
                         evidence: Sequence[EvidenceRef],
                         urls: Mapping[str, str], token: str) -> str:
    question_url = f"/share/{token}"
    decision = result.decision
    before = result.model_before.get("facts", {}) if isinstance(result.model_before, Mapping) else {}
    after = result.model_after.get("facts", {}) if isinstance(result.model_after, Mapping) else {}
    changed = []
    for fact_id in sorted(set(before) | set(after)):
        old = before.get(fact_id, {})
        new = after.get(fact_id, {})
        if old.get("value") != new.get("value") or old.get("authority") != new.get("authority"):
            changed.append(f'<div class="delta"><div class="box"><div class="tiny muted">BEFORE</div>'
                           f'<div class="val">{esc(value_label(old.get("value")))}</div><div class="mono tiny muted">{esc(old.get("value") if old.get("value") is not None else "MISSING")}</div></div>'
                           f'<div class="arrow">→</div><div class="box"><div class="tiny muted">AFTER</div>'
                           f'<div class="val">{esc(value_label(new.get("value")))}</div><div class="mono tiny muted">{esc(new.get("value") if new.get("value") is not None else "MISSING")}</div>'
                           f'<div class="tiny muted">{esc(authority_label(new.get("authority") or "MISSING"))}</div></div></div>')
    title = "Conflict preserved" if result.conflict else "Answer recorded"
    subtitle = ("Your answer disagrees with printed evidence. Both values are preserved "
                "for the engineer; nothing was applied silently." if result.conflict else
                "Thank you. SteelSpec has recorded the answer, the evidence you saw and "
                "the exact source revision. This is not an engineering approval.")
    body = f"""
<div class="receipt-banner {'conflict' if result.conflict else ''}">
  <h1>{esc(title)}</h1><p>{esc(subtitle)}</p>
</div>
<div class="grid">
  <article class="card">
    <h2>{esc(decision.chosen_option_label)}</h2>
    <div class="chips">{_chip(ROLE_LABELS.get(decision.respondent_role, decision.respondent_role), 'steel')}
      {_chip(f"{authority_label(decision.authority_state)} · {decision.authority_state}", _authority_kind(decision.authority_state))}
      {_chip("Approval: " + decision.approval_status, 'amber')}</div>
    {f'<div class="note"><b>Your comment</b>{esc(decision.free_text)}</div>' if decision.free_text else ''}
    <h3>Effect on the preliminary model</h3>
    {''.join(changed) or '<p class="muted">No model fact changed; the response is recorded in the history.</p>'}
    <div class="note amber"><b>Not an approval</b>Fabrication remains blocked. Formal engineering approval is a separate authority that this link does not carry.</div>
    <div class="actions"><a class="btn" href="{esc(question_url)}">Back to the question</a></div>
  </article>
  <article class="card">
    <h2>Evidence you saw</h2>
    {_evidence_grid(evidence, urls)}
    <p class="tiny muted">Decision {esc(decision.decision_id)} · source {esc(decision.source_document)} · SHA {esc(decision.source_sha256)}</p>
  </article>
</div>"""
    return base(f"{decision.decision_id} — recorded", body, nav=False,
                header_note="Shared clarification — answer recorded")


def render_share_closed(clarification: Clarification,
                        evidence: Sequence[EvidenceRef],
                        urls: Mapping[str, str], role: str, token: str,
                        decisions: Sequence[DecisionRecord] = ()) -> str:
    records = "".join(_decision_block(decision) for decision in decisions)
    body = f"""
<div class="hero"><div>
  <div class="kicker">Shared clarification</div>
  <h1>{esc(clarification.component)} — this question already has a response</h1>
  <p>Status: {esc(STATUS_LABELS.get(clarification.status, clarification.status))}. The record below is preserved; a new link is needed to reopen it.</p>
</div></div>
<article class="card">{records or '<p class="muted">No decision is recorded.</p>'}</article>
<article class="card"><h2>Evidence</h2>{_evidence_grid(evidence, urls)}</article>"""
    return base("Shared clarification — closed", body, nav=False,
                header_note="Shared clarification — response already recorded")


def _history_actions(clarification: Clarification) -> str:
    cid = esc(clarification.clarification_id)
    if clarification.status in (STATUS_DRAFT, STATUS_READY_TO_SEND):
        return (f'<form method="post" action="/clarifications/{cid}/send" style="display:inline">'
                '<button class="btn small" type="submit">Create local share link</button></form> '
                f'<a class="btn small" href="/compose">Edit wording</a>')
    if clarification.status in (STATUS_SENT, STATUS_VIEWED,
                                STATUS_ROUTED_TO_ENGINEER):
        return (f'<form method="post" action="/clarifications/{cid}/reissue" style="display:inline">'
                '<button class="btn small" type="submit">Re-issue local link</button></form>')
    if clarification.status == STATUS_REVIEW_REQUIRED:
        return (f'<form method="post" action="/clarifications/{cid}/escalate" style="display:inline">'
                '<input type="hidden" name="reason" value="Preserved conflict requires engineer review.">'
                '<button class="btn oxide" type="submit">Route to engineer</button></form>')
    return ""


def render_history(clarification: Clarification,
                   evidence: Sequence[EvidenceRef],
                   urls: Mapping[str, str],
                   decisions: Sequence[DecisionRecord]) -> str:
    events = "".join(
        f"""<li><div class="when">{esc(event.at)} · {esc(event.actor_role)}</div>
        <div class="what">{esc(STATUS_LABELS.get(event.status, event.status))}</div>
        <div class="small muted">{esc(event.note)}</div></li>"""
        for event in clarification.events)
    records = "".join(_decision_block(decision) for decision in decisions)
    body = f"""
<div class="hero"><div>
  <div class="kicker">Clarification {esc(clarification.clarification_id)}</div>
  <h1>{esc(clarification.title)}</h1>
  <p>Every state change, response, source address and evidence snapshot. This page is the audit trail.</p>
</div><div class="chips">{_chip(STATUS_LABELS.get(clarification.status, clarification.status), _status_kind(clarification.status))}
{_chip(ROLE_LABELS.get(clarification.intended_role, clarification.intended_role), 'steel')}{_chip('Fabrication: ' + clarification.fabrication_impact, 'red')}</div></div>
<div class="grid">
  <div>
    <article class="card">
      <h2>Question</h2>
      <p class="lede">{esc(clarification.question)}</p>
      <p class="small muted">{esc(clarification.why)}</p>
      <h3>SteelSpec interpretation</h3>
      <div class="note steel">{esc(clarification.interpretation)}</div>
      <h3>Recorded decisions</h3>
      {records or '<p class="muted">No decision yet.</p>'}
      <div class="actions">{_history_actions(clarification)}</div>
    </article>
    <article class="card"><h2>Lifecycle</h2><ul class="timeline">{events}</ul></article>
  </div>
  <div>
    <article class="card"><h2>Evidence</h2>{_evidence_grid(evidence, urls)}</article>
    <article class="card"><h2>Record identity</h2>
      <p class="small"><b>Subject</b><br><span class="mono">{esc(clarification.subject_key)}</span></p>
      <p class="small"><b>Source</b><br>{esc(clarification.source_id)}<br><span class="mono">{esc(clarification.source_sha256)}</span><br>Revision {esc(clarification.revision)}</p>
      <p class="small"><b>Category</b><br>{esc(CATEGORY_LABELS.get(clarification.category, clarification.category))}</p>
      <div class="actions"><a class="btn" href="/">Back to the queue</a></div>
    </article>
  </div>
</div>"""
    return base(f"{clarification.clarification_id} — history", body)


def render_composer(clarifications: Sequence[Clarification]) -> str:
    rows = []
    for clarification in clarifications:
        edit = ""
        if clarification.status == STATUS_DRAFT:
            edit = f"""<form method="post" action="/clarifications/{esc(clarification.clarification_id)}/edit">
  <label class="field">Question wording (edit before sending)</label>
  <textarea name="question">{esc(clarification.question)}</textarea>
  <label class="field">Why SteelSpec is asking</label>
  <textarea name="why">{esc(clarification.why)}</textarea>
  <div class="actions"><button class="btn small" type="submit">Save wording</button></div>
</form>"""
        send = ""
        if clarification.status == STATUS_DRAFT:
            send = (f'<form method="post" action="/clarifications/{esc(clarification.clarification_id)}/send">'
                    '<button class="btn small primary" type="submit">Create local share link</button></form>')
        rows.append(f"""<article class="card">
  <div class="chips">{_chip(clarification.component, 'oxide')}
    {_chip(CATEGORY_LABELS.get(clarification.category, clarification.category), 'ghost')}
    {_chip(ROLE_LABELS.get(clarification.intended_role, clarification.intended_role), 'steel')}
    {_chip(STATUS_LABELS.get(clarification.status, clarification.status), _status_kind(clarification.status))}</div>
  <h2>{esc(clarification.title)}</h2>
  <p class="lede">{esc(clarification.question)}</p>
  <p class="small muted">{esc(clarification.why)}</p>
  <div class="note"><b>Information needed</b>{esc(clarification.information_needed)}</div>
  <div class="note amber"><b>Downstream impact</b>{esc(clarification.downstream_impact)}</div>
  {edit}
  <div class="actions">{send}<a class="btn small" href="/clarifications/{esc(clarification.clarification_id)}">History</a></div>
</article>""")
    body = f"""
<div class="hero"><div>
  <div class="kicker">Visual clarification composer</div>
  <h1>SteelSpec has prepared the questions</h1>
  <p>Each draft was composed from an unresolved field or conflict, bound to the affected component and its verified source crops. Edit the wording; the evidence and options stay attached. SteelSpec does not create a duplicate question for the same subject and revision.</p>
</div><form method="post" action="/compose"><button class="btn primary" type="submit">Run composer again (idempotent)</button></form></div>
{''.join(rows) or '<article class="card"><h2>No clarifications</h2><p class="muted">The evidence pack produced no open questions.</p></article>'}"""
    return base("Composer — visual clarifications", body)


def render_error(code: str, message: str, status: int = 400) -> str:
    body = f"""
<div class="hero"><div><div class="kicker">Request refused</div>
<h1>This link or action cannot proceed</h1>
<p>The refusal is named, not guessed at. Nothing was recorded and nothing was applied.</p></div></div>
<article class="card">
  <div class="error-code">{esc(code)}</div>
  <p>{esc(message)}</p>
  <div class="note amber"><b>Access boundary</b>A share link is scoped to one clarification and one role. It cannot be elevated by the request, reused on another question, or used after it expires or is revoked.</div>
  <div class="actions"><a class="btn" href="/">Back to the local review queue</a></div>
</article>"""
    return base(f"Refused — {code}", body, nav=False,
                header_note="Refused request")


def render_decision_index(decisions: Sequence[DecisionRecord]) -> str:
    rows = []
    for decision in decisions:
        rows.append(f"""<li>
  <div><a href="/receipt/{esc(decision.decision_id)}"><b>{esc(decision.decision_id)}</b> — {esc(decision.component)}</a>
    <div class="small muted">{esc(decision.chosen_option_label)} · {esc(authority_label(decision.authority_state))}</div>
    <div class="tiny muted">{esc(decision.decision_time)} · {esc(decision.respondent_role.lower())} · approval: {esc(decision.approval_status)}</div>
  </div>
  {_chip(decision.review_status, _status_kind(decision.review_status))}
</li>""")
    body = f"""
<div class="hero"><div>
  <div class="kicker">Decision history</div>
  <h1>Every recorded response</h1>
  <p>An auditable list of the decisions made in this local workspace. Each one links back to the question, the evidence shown and the source revision.</p>
</div></div>
<article class="card"><ul class="list">{''.join(rows) or '<li class="muted">No decisions yet.</li>'}</ul></article>"""
    return base("Decision history", body)
