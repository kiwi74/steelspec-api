"""
Milestone 7AP — the review UI's presentation layer, UX pass.

Renders the existing 7AM view model into plain HTML pages, restyled so a
human reviewer sees the workflow's own questions first: what needs
attention, why, and which missing fact each task asks for. It consumes ONLY
the frozen view-model objects (never the workflow, never the contract
layer, never the filesystem, the network or the environment) plus the
existing answer-payload vocabulary constants, and it computes nothing:
every label, count, blocker, task, evidence string, AI value, action and
status on the pages comes verbatim from the view.

HARD RULES:

  - single render contract: `ProjectReviewView` / `ConnectionReviewView`.
  - no decisions, no counts, no statuses, no inference — everything is
    printed from the view's own fields; the dashboard shows the view's own
    counts and summaries, never recomputed totals.
  - failure states stay what they are: "Generation failed", "Verification
    failed" and "No artifact" are the view's own labels, never replaced;
    the verified banner renders ONLY when the view itself reports
    "Verified" (7AG stays authoritative — file names prove nothing).
  - AI values and evidence are shown byte-for-byte, never interpreted,
    converted or decorated (M12 stays M12, SQ4 12mm stays SQ4 12mm).
  - blocker/task relationships come from the view's own fields
    (blocker.task_type matched against the tasks the view supplies) —
    never rebuilt from codes; a blocker with no related task gets no link.
  - no bypass actions: the only rendered controls map to the view's own
    REVIEW / RESOLVE / REFRESH actions and nothing else.
  - the page-exception surface (J18) renders one Retry control per unread page,
    and ONLY for a page whose own view carries that action: there is no
    project-level retry, no "retry all", and nothing on that page initiates
    anything by being rendered. The retry result banner is green only when the
    view's notice says J17 resolved the page, red when it says J17 did not, and
    neutral when J17 said nothing — the state code is always printed.
  - deterministic: fixed markup, fixed field names, no generated ids, no
    timestamps, no randomness, order exactly as supplied by the view.
  - resolution input widgets are driven solely by each task's authoritative
    `answer_type` (7AC's vocabulary); an unsupported answer type is stated
    as unsupported — never guessed at, never silently accepted.
  - all styling is the local stylesheet embedded in this module; no
    framework, no external assets, no frontend runtime.
"""

import html

from app.cad_engine.exception_resolution import (
    ANSWER_ACKNOWLEDGMENT,
    ANSWER_APPROVE_REVIEW,
    ANSWER_ATTACHMENT_PLACEMENT_VALUE,
    ANSWER_BOLT_CALLOUT_VALUE,
    ANSWER_ATTACHMENTS_VALUE,
    ANSWER_AUTOMATION_CONFIRMATION,
    ANSWER_CONFIRMED_FIELDS,
    ANSWER_CONNECTION_IDENTITY,
    ANSWER_CONNECTION_TYPE_VALUE,
    ANSWER_WELDED_JOINT_VALUE,
    ANSWER_HOLES_VALUE,
    ANSWER_LOCATION_VALUE,
    ANSWER_MATERIAL_VALUE,
    ANSWER_MEMBER_POSITION_ATTACHMENTS,
    ANSWER_MEMBER_REVIEW_VALUES,
    ANSWER_MEMBER_SELECTION,
    ANSWER_PLATE_VALUE,
    ANSWER_POSITION_VALUE,
)
from app.cad_engine.page_exception_contract import ACTION_RETRY_PAGE
from app.cad_engine.page_exception_view_model import PageExceptionListView
from app.cad_engine.review_view_model import (
    ACTION_REFRESH,
    ACTION_RESOLVE,
    ACTION_REVIEW,
    ConnectionReviewView,
    ProjectReviewView,
    TaskView,
)

__all__ = [
    "SUPPORTED_ANSWER_TYPES", "render_annotation_evidence_page",
    "render_connection_detail_page", "render_message_page",
    "render_page_exceptions_page", "render_project_page", "render_unbound_page",
    "render_workflow_review_page", "task_input_names", "unsupported_tasks",
]

# The deliberately small set of answer payload types this vertical slice can
# gather. Everything else is refused outright — never silently accepted.
SUPPORTED_ANSWER_TYPES = frozenset({
    ANSWER_APPROVE_REVIEW,
    ANSWER_AUTOMATION_CONFIRMATION,
    ANSWER_ACKNOWLEDGMENT,
    ANSWER_CONNECTION_IDENTITY,
    ANSWER_CONNECTION_TYPE_VALUE,
    ANSWER_WELDED_JOINT_VALUE,
    ANSWER_POSITION_VALUE,
    ANSWER_MEMBER_SELECTION,
    ANSWER_CONFIRMED_FIELDS,
    ANSWER_ATTACHMENTS_VALUE,
    ANSWER_ATTACHMENT_PLACEMENT_VALUE,
    ANSWER_MEMBER_POSITION_ATTACHMENTS,
    ANSWER_MEMBER_REVIEW_VALUES,
    ANSWER_PLATE_VALUE,
    ANSWER_HOLES_VALUE,
    ANSWER_LOCATION_VALUE,
    ANSWER_MATERIAL_VALUE,
    ANSWER_BOLT_CALLOUT_VALUE,
})


def _esc(text):
    """HTML-escapes text content; quotes survive so verbatim values like
    'M12' stay readable exactly as the view carries them."""
    return html.escape("" if text is None else str(text), quote=False)


def _esc_attr(text):
    return html.escape("" if text is None else str(text), quote=True)


# --------------------------------------------------------------------------------------
# The local stylesheet — restrained, desktop-first, colour used only alongside text.
# --------------------------------------------------------------------------------------
_STYLE = """
:root { --ink:#22303c; --muted:#5c6b7a; --line:#dde4ea; --paper:#ffffff;
        --ground:#f4f6f8; --link:#1f5c99; --focus:#7ab0e0;
        --attention:#8a5a00; --attention-bg:#fff4dc; --attention-line:#f0dcae;
        --verified:#17603a; --verified-bg:#e4f5ea; --verified-line:#bfe5cd;
        --error:#9c2626; --error-bg:#fdeaea; --error-line:#f2c4c4; }
* { box-sizing: border-box; }
body { margin: 0; background: var(--ground); color: var(--ink);
       font: 15px/1.55 -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Helvetica, Arial, sans-serif; }
main { max-width: 900px; margin: 0 auto; padding: 24px 20px 64px; }
a { color: var(--link); }
a:hover { color: #14446f; }
:focus-visible { outline: 3px solid var(--focus); outline-offset: 2px; }
.brand { font-size: 12px; letter-spacing: .16em; text-transform: uppercase;
         color: var(--muted); font-weight: 700; }
.masthead { padding: 28px 0 4px; }
.masthead h1 { margin: 4px 0 2px; font-size: 28px; line-height: 1.2; }
.meta { color: var(--muted); margin: 0; font-size: 14px; }
.backlink { margin: 12px 0 0; }
.summary { display: flex; gap: 12px; margin: 14px 0 8px; flex-wrap: wrap; }
.stat { background: var(--paper); border: 1px solid var(--line); border-radius: 10px;
        padding: 12px 18px; min-width: 130px; }
.stat strong { display: block; font-size: 26px; line-height: 1.15; }
.stat span { color: var(--muted); font-size: 13px; }
.stat-attention strong { color: var(--attention); }
.stat-verified strong { color: var(--verified); }
.summary-line, .counts-line { color: var(--muted); font-size: 13px; margin: 4px 0; }
h2 { font-size: 18px; margin: 30px 0 10px; }
.card { background: var(--paper); border: 1px solid var(--line); border-radius: 10px;
        padding: 16px 18px; margin: 0 0 12px; }
.connection-card { display: block; text-decoration: none; color: inherit; }
.connection-card:hover { border-color: var(--focus); }
.connection-card .row { display: flex; justify-content: space-between;
        align-items: baseline; gap: 12px; flex-wrap: wrap; }
.connection-card .ref { font-size: 17px; font-weight: 700; }
.connection-card .issues { color: var(--attention); font-weight: 700; }
.connection-card .line { color: var(--muted); font-size: 14px; margin-top: 4px; }
.connection-card .go { color: var(--link); font-weight: 700; white-space: nowrap; }
.chip { display: inline-block; padding: 1px 10px; border-radius: 999px; font-size: 12px;
        font-weight: 700; border: 1px solid transparent; white-space: nowrap; }
.chip-attention { background: var(--attention-bg); color: var(--attention);
        border-color: var(--attention-line); }
.chip-verified { background: var(--verified-bg); color: var(--verified);
        border-color: var(--verified-line); }
.chip-error { background: var(--error-bg); color: var(--error);
        border-color: var(--error-line); }
.chip-neutral { background: #eef1f4; color: #46566a; border-color: #d9e0e7; }
.attention-banner { border-left: 5px solid #d99b26; }
.success-banner { border-left: 5px solid #2e9e5b; background: #f2faf5; }
.fail-banner { border-left: 5px solid #c93a3a; background: #fdf6f6; }
.banner-label { font-size: 12px; letter-spacing: .1em; text-transform: uppercase;
        color: var(--muted); font-weight: 700; }
.banner .big { font-size: 19px; font-weight: 700; margin: 4px 0 10px; }
.blocker { padding: 10px 0; border-bottom: 1px solid #eef1f4; }
.blocker:last-child { border-bottom: none; }
.blocker .head { display: flex; justify-content: space-between; gap: 10px;
        align-items: baseline; flex-wrap: wrap; }
.blocker h3 { font-size: 15px; margin: 0; }
.blocker p { margin: 4px 0; color: #46566a; }
.blocker .meta { font-size: 13px; }
dl.meta-list { display: grid; grid-template-columns: max-content 1fr; gap: 2px 16px;
        margin: 10px 0; }
dl.meta-list dt, .kv dt { color: var(--muted); font-weight: 600; }
dl.meta-list dd, .kv dd { margin: 0; }
.kv { display: grid; grid-template-columns: max-content 1fr; gap: 2px 16px; }
.kv dd { overflow-wrap: anywhere; }
.note { font-size: 13px; color: var(--muted); }
.evidence { font-size: 16px; }
ol.tasks { list-style: none; margin: 0; padding: 0; counter-reset: task; }
.task { background: var(--paper); border: 1px solid var(--line);
        border-left: 4px solid #d99b26; border-radius: 10px;
        padding: 14px 18px; margin: 0 0 12px; }
.task.answered { border-left-color: #2e9e5b; }
.task .t-head { display: flex; justify-content: space-between; gap: 10px;
        align-items: baseline; flex-wrap: wrap; }
.task h3 { font-size: 15px; margin: 0; }
.task h3::before { counter-increment: task; content: counter(task) ". "; color: var(--muted); }
.task .desc { margin: 6px 0; color: #46566a; }
.task .task-meta, .task .current { font-size: 13px; color: var(--muted); margin: 3px 0; }
.input-row { margin-top: 10px; }
.input-row label, .field-label { display: block; font-size: 13px; font-weight: 700;
        color: #46566a; margin: 8px 0 3px; }
.task input[type="text"], .task textarea, .card textarea {
        width: 100%; max-width: 540px; padding: 8px 10px; border: 1px solid #b9c5d0;
        border-radius: 6px; font: inherit; background: var(--paper); }
.task textarea, .card textarea { min-height: 64px; }
.btn { display: inline-block; border: 1px solid #b9c5d0; background: var(--paper);
        color: var(--ink); border-radius: 8px; padding: 9px 16px; font: inherit;
        font-weight: 700; cursor: pointer; text-decoration: none; }
.btn:hover { border-color: var(--focus); }
.btn-primary { background: var(--link); border-color: var(--link); color: #ffffff; }
.btn-primary:hover { background: #14446f; }
.actions { margin: 12px 0; }
.unsupported { color: var(--error); font-weight: 700; }
.file-list { font-size: 13px; color: #46566a; margin: 4px 0 0; }
.msg-page .card { max-width: 640px; }
table.evidence { border-collapse: collapse; width: 100%; background: var(--paper);
        border: 1px solid var(--line); border-radius: 10px; font-size: 13px; }
table.evidence th, table.evidence td { text-align: left; vertical-align: top;
        padding: 6px 10px; border-bottom: 1px solid #eef1f4; white-space: nowrap; }
table.evidence th { color: var(--muted); font-weight: 600; }
table.evidence td:last-child { white-space: normal; min-width: 220px; }
table.evidence pre { white-space: pre-wrap; overflow-wrap: anywhere; margin: 4px 0 0;
        font-size: 12px; color: #46566a; }
table.evidence details summary { cursor: pointer; color: var(--link); }
@media (max-width: 640px) {
  main { padding: 16px 12px 48px; }
  .summary { gap: 8px; }
  .stat { min-width: 100px; padding: 10px 14px; }
  dl.meta-list, .kv { grid-template-columns: 1fr; }
  .task input[type="text"], .task textarea, .card textarea { max-width: 100%; }
}
"""


def _page(title, body):
    return (
        "<!doctype html><html lang=\"en\"><head><meta charset=\"utf-8\">"
        "<meta name=\"viewport\" content=\"width=device-width, initial-scale=1\">"
        f"<title>{_esc(title)}</title><style>{_STYLE}</style></head><body>"
        f"{body}"
        "</body></html>"
    )


# --------------------------------------------------------------------------------------
# Small presentational atoms — text always accompanies colour, order comes from the view.
# --------------------------------------------------------------------------------------
_CHIP_TONES = {
    "Needs review": "chip-attention",
    "Needs attention": "chip-attention",
    "Needs confirmation": "chip-attention",
    "Blocked from output": "chip-attention",
    "Blocking": "chip-attention",
    "Warning": "chip-neutral",
    "Automated": "chip-neutral",
    "Generated": "chip-neutral",
    "Verified": "chip-verified",
    "Generation failed": "chip-error",
    "Verification failed": "chip-error",
    "No artifact": "chip-error",
    "answered": "chip-verified",
    "unanswered": "chip-neutral",
    # J25's action availability, which the composition decides and this layer only shows.
    "AVAILABLE": "chip-verified",
    "UNAVAILABLE": "chip-attention",
    # J63E4 — whether a recorded decision is the one in force or superseded history.
    "In force": "chip-verified",
    "Superseded": "chip-neutral",
}


def _chip(label):
    """One status label as a chip; the tone is a presentational mapping of the
    view's own label text — the text itself is always shown, never colour alone."""
    return (
        f'<span class="chip {_CHIP_TONES.get(str(label), "chip-neutral")}">{_esc(label)}</span>'
    )


def _stat(label, value, tone=""):
    return (
        f'<div class="stat{tone}"><strong>{_esc(value)}</strong><span>{_esc(label)}</span></div>'
    )


# --------------------------------------------------------------------------------------
# Resolution form field naming — the one convention shared with the submission layer.
# --------------------------------------------------------------------------------------
def task_input_names(task: TaskView) -> tuple[str, ...]:
    """The deterministic form field names a task's inputs are submitted under."""
    if task.answer_type == ANSWER_MEMBER_POSITION_ATTACHMENTS:
        return (
            f"task_{task.task_id}_marks",
            f"task_{task.task_id}_position",
            f"task_{task.task_id}_attachments",
        )
    if task.answer_type == ANSWER_HOLES_VALUE:
        # A located hole feature carries THREE separate inputs: the reviewed values, the
        # literal source callout, and the source binding. They are separate because they are
        # different kinds of statement (interpretation, quoted evidence, declared address) and
        # must not be typed into one undifferentiated blob.
        return (
            f"task_{task.task_id}",
            f"task_{task.task_id}_source_callout",
            f"task_{task.task_id}_source_binding",
        )
    return (f"task_{task.task_id}",)


def location_frame_input_name(task: TaskView) -> str:
    """The form field a location task's DISPLAYED frame identity is submitted under.

    The value the reviewer sees is carried back verbatim, so the server can tell that the frame
    did not change between display and submission (STAGE 7J-C). It is never the authority: the
    submission boundary compares it with the project's own current frame.
    """
    return f"task_{task.task_id}_frame_id"


def unsupported_tasks(connection: ConnectionReviewView) -> tuple[TaskView, ...]:
    """The connection's tasks whose answer type this slice cannot gather."""
    return tuple(t for t in connection.tasks if t.answer_type not in SUPPORTED_ANSWER_TYPES)


# --------------------------------------------------------------------------------------
# Per-task input widgets — driven by the task's own answer_type, nothing else.
# Each control carries a label (and matching id) so the form stays accessible;
# field names are exactly the ones the submission layer reads.
# --------------------------------------------------------------------------------------
def _labelled(name, text, control):
    return (
        f'<div class="input-row"><label for="{_esc_attr(name)}">{_esc(text)}</label>'
        f"{control}</div>"
    )


def _text_input(name, placeholder=""):
    placeholder_attr = f' placeholder="{_esc_attr(placeholder)}"' if placeholder else ""
    return f'<input type="text" id="{_esc_attr(name)}" name="{_esc_attr(name)}"{placeholder_attr}>'


def _textarea(name, placeholder=""):
    placeholder_attr = f' placeholder="{_esc_attr(placeholder)}"' if placeholder else ""
    return f'<textarea id="{_esc_attr(name)}" name="{_esc_attr(name)}"{placeholder_attr}></textarea>'


def _task_inputs(task: TaskView, *, location_frame=None) -> str:
    names = task_input_names(task)
    hint = f" (choices: {', '.join(task.allowed_options)})" if task.allowed_options else ""
    if task.answer_type in (ANSWER_APPROVE_REVIEW, ANSWER_AUTOMATION_CONFIRMATION):
        return "<p class=\"note\">No input needed — submitting records the human answer.</p>"
    if task.answer_type == ANSWER_ACKNOWLEDGMENT:
        return _labelled(names[0], "Optional note", _textarea(names[0]))
    if task.answer_type == ANSWER_CONNECTION_IDENTITY:
        return _labelled(names[0], "Connection ID", _text_input(names[0]))
    if task.answer_type == ANSWER_MATERIAL_VALUE:
        return _labelled(names[0], "Material", _text_input(names[0]))
    if task.answer_type == ANSWER_CONNECTION_TYPE_VALUE:
        return _labelled(
            names[0], "Connection type",
            _text_input(names[0], "BOLTED / WELDED / BOLTED_AND_WELDED") + _esc(hint),
        )
    if task.answer_type == ANSWER_POSITION_VALUE:
        return _labelled(names[0], "Position", _text_input(names[0]) + _esc(hint))
    if task.answer_type in (ANSWER_MEMBER_SELECTION, ANSWER_CONFIRMED_FIELDS):
        return _labelled(
            names[0], "Values",
            _text_input(names[0], "comma-separated values") + _esc(hint),
        )
    if task.answer_type == ANSWER_ATTACHMENTS_VALUE:
        return _labelled(
            names[0], "Attachments",
            _textarea(names[0], "one attachment per line: member_mark|surface_reference"),
        )
    if task.answer_type == ANSWER_ATTACHMENT_PLACEMENT_VALUE:
        return _labelled(
            names[0], "Attachment placements (JSON)",
            _textarea(
                names[0],
                '[{"member_mark":"...","surface_reference":"END",'
                '"plate_face_reference":"LO","frame_id":"...",'
                '"offset_mm":[0,0,0],"rotation_deg":[0,0,0],'
                '"source_citation":"..."}]',
            )
            + '<p class="note">One object per connected member. offset_mm is measured from '
              "the member attachment face centroid to the connection plate local origin, in "
              "millimetres; rotation_deg uses the existing right-handed cq.Location "
              "convention in degrees. Every value and the source citation are the "
              "reviewer&rsquo;s own.</p>",
        )
    if task.answer_type == ANSWER_MEMBER_REVIEW_VALUES:
        # ONE textarea, one member per line — the same shape ANSWER_ATTACHMENTS_VALUE
        # already uses, because this is the same kind of input: a small table the reviewer
        # types. A member's status is not a field: `confirmed` is the only state this
        # answer records, so typing a member's length IS the act of confirming it, and
        # asking the reviewer to re-type a value with exactly one legal spelling would be
        # asking them to agree with the form rather than with the drawing.
        return _labelled(
            names[0], "Confirm members and their lengths (mm)",
            _textarea(names[0], "one member per line: member_mark|length_mm")
            + _esc(hint),
        )
    if task.answer_type == ANSWER_MEMBER_POSITION_ATTACHMENTS:
        return (
            _labelled(names[0], "Member marks", _text_input(names[0], "comma-separated member marks"))
            + _labelled(names[1], "Position", _text_input(names[1], "position (START/END)"))
            + _labelled(
                names[2], "Attachments",
                _textarea(names[2], "one attachment per line: member_mark|surface_reference"),
            )
        )
    if task.answer_type == ANSWER_LOCATION_VALUE:
        # The reviewer must SEE which declared frame the coordinates will be measured in, and
        # that exact identity is submitted with the answer so a frame that changed in between is
        # refused rather than silently applied (STAGE 7J-C). No unique current frame means no
        # location can be recorded here, and the page says so rather than offering the input.
        if not location_frame:
            return (
                '<p class="note">No declared project coordinate frame is in force, so a '
                "project-space location cannot be recorded here. Declare the project frame "
                "first, then refresh this review.</p>"
            )
        frame_id, frame_name = location_frame
        return (
            f'<p class="note">Location frame: <strong>{_esc(frame_id)}</strong>'
            + (f" — {_esc(frame_name)}" if frame_name else "")
            + " (the project&rsquo;s declared coordinate frame; coordinates are millimetres and "
            "angles are degrees).</p>"
            + _labelled(
                names[0], "Values",
                _textarea(names[0], "one field per line: key: value (x, y, z, rotation_x, "
                                    "rotation_y, rotation_z)"),
            )
            + f'<input type="hidden" name="{_esc_attr(location_frame_input_name(task))}" '
              f'value="{_esc_attr(frame_id)}">'
        )
    if task.answer_type == ANSWER_HOLES_VALUE:
        return (
            _labelled(
                names[0], "Values",
                _textarea(names[0], "one field per line: key: value (quantity, diameter_mm; "
                                    "nested values as JSON)"),
            )
            + _labelled(
                names[1], "Source callout (literal)",
                _text_input(names[1], "what the drawing prints, e.g. 4 X 22"),
            )
            + _labelled(
                names[2], "Source binding (JSON — reviewer declaration, not verification)",
                _textarea(names[2], '{"document_sha256": "...", "drawing_id": "...", '
                                    '"page_number": 9, "detail_reference": "VIEW B-B", '
                                    '"quantity": 4, "diameter_mm": 22, '
                                    '"centres": [[85,45],[255,45],[85,135],[255,135]], '
                                    '"chain_along_length_mm": [85,170,85], '
                                    '"chain_along_width_mm": [45,90,45], '
                                    '"plate_along_length_mm": 340, '
                                    '"plate_along_width_mm": 180}'),
            )
            + '<p class="note">The server matches this declared address to the recorded '
              "drawing, page and view, and checks that the declared chains place the declared "
              "centres on the reviewed plate. It does <strong>not</strong> verify the diameter "
              "or centres against the drawing: they remain the reviewer&rsquo;s interpretation "
              "of the callout, not an independent machine verification.</p>"
        )
    if task.answer_type == ANSWER_BOLT_CALLOUT_VALUE:
        return (
            _labelled(
                names[0], "Bolt call-out (JSON)",
                _textarea(names[0], '{"source_callout": "4 - M20 8.8/S BOLTS", '
                                    '"quantity": 4, "nominal_size": "M20", '
                                    '"grade_token": "8.8/S", "source_binding": '
                                    '{"drawing_id": "...", "page_number": 12, '
                                    '"detail_reference": "26/S101"}}'),
            )
            + '<p class="note">This records the call-out the drawing prints — quantity, '
              "nominal designation and the grade token verbatim. It is <strong>not</strong> "
              "physical hardware and the sheet says so; length, standard, thread, nuts, "
              "washers and anchors are not stated.</p>"
        )
    if task.answer_type in (ANSWER_PLATE_VALUE, ANSWER_WELDED_JOINT_VALUE):
        return _labelled(
            names[0], "Values",
            _textarea(names[0], "one field per line: key: value (nested values as JSON)"),
        )
    return (
        f'<p class="unsupported">This task&rsquo;s answer type ({_esc(task.answer_type)}) is not '
        "supported by this UI yet — the connection cannot be resolved here.</p>"
    )


def _task_sections(tasks, *, interactive=True, location_frame=None):
    """The resolution tasks as a numbered sequence of small decisions. Completed
    state comes from the task's own `resolved` field — never invented locally.
    When `interactive` is false the sequence is read-only: the same truth,
    without inputs, for connections the view says cannot be resolved here."""
    sections = []
    for task in tasks:
        state_chip = _chip("answered" if task.resolved else "unanswered")
        details = [f"Task {_esc(task.task_id)}", f"answer type {_esc(task.answer_type)}"]
        if task.field:
            details.append(f"field {_esc(task.field)}")
        if task.required:
            details.append("required")
        current = (
            f'<p class="current">Current AI value: {_esc(task.current_value)}</p>'
            if task.current_value else ""
        )
        choices = (
            f'<p class="task-meta">Choices: {_esc(", ".join(task.allowed_options))}</p>'
            if task.allowed_options else ""
        )
        inputs = _task_inputs(task, location_frame=location_frame) if interactive else ""
        sections.append(
            f'<li class="task{" answered" if task.resolved else ""}" id="task-{_esc_attr(task.task_id)}">'
            f'<div class="t-head"><h3>{_esc(task.title)}</h3>{state_chip}</div>'
            f'<p class="desc">{_esc(task.description)}</p>'
            f'<p class="task-meta">{" · ".join(details)}</p>'
            f"{current}{choices}"
            f"{inputs}"
            "</li>"
        )
    return "".join(sections)


# --------------------------------------------------------------------------------------
# Blockers, warnings and their view-supplied relationship to tasks.
# --------------------------------------------------------------------------------------
def _blocker_items(blockers, task_by_type):
    """Blockers as readable items; when the view names the related task type, the
    item links straight to that task's section — the relationship is the view's own."""
    items = []
    for blocker in blockers:
        related = task_by_type.get(blocker.task_type) if blocker.task_type else None
        bits = [f"code {_esc(blocker.code)}"]
        if blocker.field:
            bits.append(f"field {_esc(blocker.field)}")
        if related:
            bits.append(
                f'<a href="#task-{_esc_attr(related)}">Task {_esc(related)} ↓</a>'
            )
        elif blocker.task_type:
            bits.append(f"task {_esc(blocker.task_type)}")
        meta = f'<p class="meta">{" · ".join(bits)}</p>' if bits else ""
        items.append(
            '<div class="blocker">'
            f'<div class="head"><h3>{_esc(blocker.title)}</h3>{_chip(blocker.severity_label)}</div>'
            f"<p>{_esc(blocker.message)}</p>"
            f"{meta}"
            "</div>"
        )
    return "".join(items)


def _extracted_items(extracted):
    """The AI's extracted values, grouped and verbatim — observations, not facts."""
    groups = (
        ("Member references", extracted.member_references),
        ("Bolt readings", extracted.bolt_readings),
        ("Plate readings", extracted.plate_readings),
        ("Weld readings", extracted.weld_readings),
        ("Malformed readings", extracted.malformed_readings),
        ("Unrecognised readings", extracted.unrecognised_readings),
        ("Connection type", extracted.connection_type),
        ("Confidence", extracted.confidence),
        ("Material", extracted.material),
    )
    rows = []
    for label, value in groups:
        if isinstance(value, tuple):
            shown = ", ".join(str(entry) for entry in value) if value else "(none)"
        else:
            shown = str(value) if value else "(none)"
        rows.append(f"<dt>{_esc(label)}</dt><dd>{_esc(shown)}</dd>")
    return "".join(rows)


def _output_section(connection):
    """The output/verification truth from the view alone. The verified banner
    renders ONLY when the view reports 'Verified' — never inferred from files."""
    output = connection.output
    labels = [label for label in (output.output_label, output.verification_label) if label]
    if not labels and not output.generated_files:
        return ""
    if output.verification_label == "Verified":
        banner = (
            '<section class="card success-banner banner">'
            '<div class="banner-label">&#10003; Connection verified</div>'
            f'<p class="big">{_esc(connection.identity.display_reference or connection.identity.package_id)}</p>'
            f'<p>{" ".join(_chip(label) for label in (connection.decision_label, output.output_label, output.verification_label) if label)}</p>'
        )
    elif output.verification_label in ("Verification failed", "No artifact") \
            or output.output_label == "Generation failed":
        banner = (
            '<section class="card fail-banner banner">'
            '<div class="banner-label">Output status</div>'
            f'<p>{" ".join(_chip(label) for label in labels)}</p>'
        )
    else:
        banner = (
            '<section class="card banner">'
            '<div class="banner-label">Output status</div>'
            f'<p>{" ".join(_chip(label) for label in labels)}</p>'
        )
    if output.generated_files:
        files = "<ul class=\"file-list\">" + "".join(
            f"<li>{_esc(name)}</li>" for name in output.generated_files
        ) + "</ul>"
        banner = banner + files
    return banner + "</section>"


# --------------------------------------------------------------------------------------
# Action controls — the view's own actions mapped to the existing operations.
# --------------------------------------------------------------------------------------
def _project_action_controls(actions):
    controls = []
    for action in actions:
        if action.action == ACTION_REFRESH:
            controls.append(
                '<form method="post" action="/refresh"><button class="btn">Refresh</button></form>'
            )
        elif action.action == ACTION_REVIEW:
            controls.append("<span class=\"note\">Review — the project needs a human decision.</span>")
        else:
            controls.append(f"<span class=\"note\">{_esc(action.label)}</span>")
    return " ".join(controls)


def _connection_card(connection):
    """One compact dashboard card: what needs attention, how many issues, and
    where to open it — the contract's own summary line, nothing invented."""
    ref = connection.identity.display_reference or connection.identity.package_id
    chips = [
        label for label in (
            connection.decision_label,
            connection.output.output_label,
            connection.output.verification_label,
        ) if label
    ]
    issues = (
        f'<span class="issues">{len(connection.blockers)} issues</span>'
        if connection.attention.requires_attention else ""
    )
    summary = f'<div class="line">{_esc(connection.summary)}</div>' if connection.summary else ""
    go = "Review →" if connection.attention.requires_attention else "Details →"
    return (
        f'<a class="card connection-card" href="/connections/{_esc_attr(connection.identity.package_id)}">'
        f'<div class="row"><span class="ref">{_esc(ref)}</span>{issues}</div>'
        f"{summary}"
        f'<div class="row"><span class="line">{" ".join(_chip(label) for label in chips)}</span>'
        f'<span class="go">{_esc(go)}</span></div>'
        "</a>"
    )


# --------------------------------------------------------------------------------------
# The two real pages.
# --------------------------------------------------------------------------------------
def render_project_page(view: ProjectReviewView) -> str:
    """Renders the project dashboard from a ProjectReviewView alone: identity,
    the view's own counts, then attention first, completed second."""
    review_cards = "".join(_connection_card(c) for c in view.review_items)
    completed_cards = "".join(_connection_card(c) for c in view.completed_items)
    total = len(view.review_items) + len(view.completed_items)
    counts = view.counts
    body = (
        "<main>"
        "<header class=\"masthead\">"
        "<div class=\"brand\">SteelSpec review</div>"
        f"<h1>{_esc(view.project_id)}</h1>"
        f'<p class="meta">Revision {view.revision} · Status {_chip(view.status_label)}</p>'
        "</header>"
        '<section class="summary">'
        + _stat("connections", total)
        + _stat("need attention", view.requiring_attention, " stat-attention")
        + _stat("verified", view.verified, " stat-verified")
        + "</section>"
        f'<p class="counts-line">Counts: {counts.review} review · {counts.confirmation} confirmation'
        f' · {counts.auto} automated · {counts.blocked} blocked</p>'
        f'<p class="summary-line">{_esc(view.summary)}</p>'
        f'<p class="actions">{_project_action_controls(view.actions)}</p>'
        "<h2>Needs your attention</h2>"
        + (review_cards or '<p class="note">None — nothing needs attention.</p>')
        + "<h2>Completed / verified</h2>"
        + (completed_cards or '<p class="note">None yet.</p>')
        + "</main>"
    )
    return _page("SteelSpec review", body)


def _provenance_rows(provenance):
    """The view's own provenance entries as definition rows, in the view's order."""
    return "".join(
        f"<dt>{_esc(p.field)}</dt>"
        f"<dd>{_esc(p.provenance)} ({_esc(p.provenance_label)})</dd>"
        for p in provenance
    )


def _evidence_block(evidence, source_document_sha256=None):
    """The drawing evidence the view carries, printed verbatim.

    `source_document_sha256`, when the caller has it, is the SERVER's recorded hash of the
    source document. It is shown so a reviewer can state the address they are binding to; it
    is not printed as proof of any value.
    """
    sha_row = (
        '<p class="evidence">Source document SHA-256 (recorded): '
        f"<strong>{_esc(source_document_sha256)}</strong></p>"
        if source_document_sha256 else ""
    )
    return (
        "<h2>Drawing evidence</h2>"
        f'<div class="card"><p class="evidence">{_esc(evidence.evidence_text)}</p>{sha_row}</div>'
    )


def render_connection_detail_page(project_view: ProjectReviewView, connection: ConnectionReviewView,
                                  *, location_frame=None, source_document_sha256=None) -> str:
    """Renders one connection's review detail page from the view model alone,
    ordered for a human decision: identity, attention, output truth, evidence,
    AI values, provenance, then the resolution tasks and the single submit."""
    ident = connection.identity
    task_by_type = {task.task_type: task.task_id for task in connection.tasks}
    attention = ""
    if connection.attention.requires_attention:
        warning_items = ""
        if connection.warnings:
            warning_items = "".join(
                '<div class="blocker">'
                f'<div class="head"><h3>{_esc(w.title)}</h3>{_chip(w.severity_label)}</div>'
                f"<p>{_esc(w.message)}</p>"
                "</div>"
                for w in connection.warnings
            )
        attention = (
            '<section class="card attention-banner banner">'
            '<div class="banner-label">Needs your attention</div>'
            f'<p class="big">{len(connection.blockers)} items need resolution</p>'
            + _blocker_items(connection.blockers, task_by_type)
            + warning_items
            + "</section>"
        )
    output = _output_section(connection)
    provenance_rows = _provenance_rows(connection.provenance)
    tasks = connection.tasks
    actions = {action.action for action in connection.actions}
    unsupported = unsupported_tasks(connection)
    if ACTION_RESOLVE in actions and not unsupported:
        resolution_area = (
            "<h2>Resolve connection</h2>"
            f'<form method="post" action="/connections/{_esc_attr(ident.package_id)}/resolve">'
            f'<input type="hidden" name="revision" value="{project_view.revision}">'
            f'<ol class="tasks">{_task_sections(tasks, location_frame=location_frame)}</ol>'
            '<div class="card">'
            '<label class="field-label" for="evidence">Evidence note (required when '
            'supplying hole centres or a source binding)</label>'
            '<textarea id="evidence" name="evidence" '
            'placeholder="Reference the drawing, including page and view, or note what you '
            'supplied"></textarea>'
            '<br><br><button class="btn btn-primary">Resolve connection</button>'
            "</div>"
            "</form>"
        )
    elif unsupported:
        resolution_area = (
            "<h2>Actions</h2>"
            '<div class="card"><p class="unsupported">This connection cannot be resolved '
            "from this UI slice: unsupported task answer type(s) "
            f"{', '.join(_esc(t.answer_type) for t in unsupported)}.</p></div>"
        )
    else:
        read_only = (
            "<h2>Resolution tasks</h2>"
            f'<ol class="tasks">{_task_sections(tasks, interactive=False)}</ol>'
            if tasks else ""
        )
        resolution_area = (
            read_only
            + "<h2>Actions</h2>"
            + '<div class="card"><p class="note">No actions available for this connection.</p></div>'
        )
    connection_id = (
        _esc(ident.connection_id) if ident.connection_id
        else '<span class="note">Connection ID not yet supplied</span>'
    )
    body = (
        "<main>"
        '<p class="backlink"><a href="/">&#8592; Back to project</a></p>'
        "<header class=\"masthead\">"
        '<div class="brand">Connection review</div>'
        f"<h1>{_esc(ident.package_id)}</h1>"
        '<dl class="meta-list">'
        f"<dt>Decision</dt><dd>{_chip(connection.decision_label)}</dd>"
        f"<dt>Connection</dt><dd>{connection_id}</dd>"
        f"<dt>Project</dt><dd>{_esc(ident.project_id) if ident.project_id else '&mdash;'}</dd>"
        f"<dt>Revision</dt><dd>{ident.revision}</dd>"
        "</dl>"
        "</header>"
        + f"{attention}"
        + f"{output}"
        + _evidence_block(connection.evidence, source_document_sha256)
        + "<h2>AI-extracted values</h2>"
        + '<p class="note">Extracted observations from the drawing — not confirmed engineering facts.</p>'
        + f'<div class="card"><dl class="kv">{_extracted_items(connection.extracted)}</dl></div>'
        + "<h2>Provenance</h2>"
        + (f'<div class="card"><dl class="kv">{provenance_rows}</dl></div>' if provenance_rows
           else '<div class="card"><p class="note">None recorded.</p></div>')
        + f"{resolution_area}"
        + "</main>"
    )
    return _page(f"Connection {ident.package_id}", body)


# --------------------------------------------------------------------------------------
# The production connection-review page (J25) — one authorized project's review, composed
# by `app/production_connection_review.py` and handed here as plain data.
#
# This layer escapes and arranges, and decides nothing: the identity, the coverage, the
# recorded state, the queue and the availability of every action all arrive already
# determined. There are no controls on this page and no form of any kind — each action the
# views carry is listed with what the composition says can be done with it, and reviewing
# is the reading the page already provides. The two bands (the reconstruction and the
# recorded state) are rendered by the same atoms, so one cannot drift from the other.
# --------------------------------------------------------------------------------------
def _review_section(connection):
    """One connection, read-only: what it is, why it needs attention, what was read for
    it, and its tasks without inputs. Everything is the view's own — nothing recomputed."""
    ident = connection.identity
    ref = ident.display_reference or ident.package_id
    task_by_type = {task.task_type: task.task_id for task in connection.tasks}
    chips = " ".join(
        _chip(label) for label in (
            connection.decision_label,
            connection.output.output_label,
            connection.output.verification_label,
        ) if label
    )
    provenance_rows = _provenance_rows(connection.provenance)
    tasks = connection.tasks
    return (
        '<section class="card">'
        f'<div class="head"><h3>{_esc(ref)}</h3>{_chip(connection.decision_label)}</div>'
        f'<p class="line">{_esc(connection.summary)}</p>'
        f'<p>{chips}</p>'
        '<dl class="meta-list">'
        f"<dt>Connection</dt><dd>{_esc(ident.connection_id) if ident.connection_id else '&mdash;'}</dd>"
        f"<dt>Project</dt><dd>{_esc(ident.project_id) if ident.project_id else '&mdash;'}</dd>"
        f"<dt>Revision</dt><dd>{ident.revision}</dd>"
        "</dl>"
        + _blocker_items(connection.blockers, task_by_type)
        + _blocker_items(connection.warnings, {})
        + _output_section(connection)
        + _evidence_block(connection.evidence)
        + "<h4>AI-extracted values</h4>"
        + f'<div class="card"><dl class="kv">{_extracted_items(connection.extracted)}</dl></div>'
        + "<h4>Provenance</h4>"
        + (f'<div class="card"><dl class="kv">{provenance_rows}</dl></div>' if provenance_rows
           else '<div class="card"><p class="note">None recorded.</p></div>')
        + ("<h4>Resolution tasks (read-only)</h4>"
           f'<ol class="tasks">{_task_sections(tasks, interactive=False)}</ol>'
           if tasks else "")
        + "</section>"
    )


def _review_sections(view):
    """Every connection of one view, attention first — the view's own two groups, in the
    view's own order within each. This function reorders nothing."""
    parts = []
    for connection in tuple(view.review_items) + tuple(view.completed_items):
        parts.append(_review_section(connection))
    return "".join(parts)


def render_workflow_review_page(view, *, identity=(), coverage=(), capture_runs=(),
                                persisted_code="", persisted_revisions=(), persisted_view=None,
                                recorded_readings=(), evidence_quality=(), member_evidence=(),
                                limitations=(), refusal_code="", refusal_detail="",
                                action_prefix=""):
    """One project's review as a page: identity, extraction coverage, the reconstructed
    queue, what can and cannot be done, and the recorded state beside it.

    `view` may be absent (the reconstruction refused); the recorded band is rendered
    whatever the reconstruction did, and the absence of recorded state is stated with the
    store's own code rather than filled in. Nothing here writes or reads.

    `recorded_readings` (J81) arrives as `(task, field statement, evidence statement)`
    triples already composed by the production caller, exactly as `limitations` does: the
    two statements are engineering statements, and this layer prints and escapes what it is
    handed without deciding anything about either.
    """
    if view is not None:
        heading = view.project_id
        masthead_meta = (
            f'<p class="meta">Revision {view.revision} · Status {_chip(view.status_label)}</p>'
        )
        queue = (
            "<h2>Connection review</h2>"
            + (_review_sections(view) or '<p class="note">No connection was reconstructed.</p>')
        )
    else:
        heading = persisted_view.project_id if persisted_view is not None else ""
        masthead_meta = '<p class="meta">No reconstruction — see the refusal below.</p>'
        queue = ""
    refusal = (
        '<section class="card attention-banner banner">'
        '<div class="banner-label">Not reconstructed</div>'
        f'<p class="big">{_esc(refusal_code)}</p>'
        f"<p>{_esc(refusal_detail)}</p>"
        "</section>"
    ) if refusal_code else ""
    identity_body = "".join(
        f"<dt>{_esc(label)}</dt><dd>{_esc(value)}</dd>" for label, value in identity
    )
    coverage_body = "".join(
        f"<dt>{_esc(label)}</dt><dd>{_esc(value)}</dd>" for label, value in coverage
    )
    runs = ", ".join(str(run) for run in capture_runs) if capture_runs else "(none)"
    revisions = (
        ", ".join(str(revision) for revision in persisted_revisions)
        if persisted_revisions else "(none)"
    )
    if persisted_view is not None:
        recorded_body = (
            f'<p class="meta">Recorded revision {persisted_view.revision} · Status '
            f'{_chip(persisted_view.status_label)}</p>'
            f'<p class="summary-line">{_esc(persisted_view.summary)}</p>'
            + _review_sections(persisted_view)
        )
    else:
        recorded_body = (
            '<p class="note">No connection-review state is persisted for this project. '
            "Reading this page changes nothing: nothing was created, recorded or advanced.</p>"
        )
    limit_items = "".join(
        '<div class="blocker">'
        f'<div class="head"><h3>{_esc(label)}</h3>{_chip(state)}</div>'
        f"<p>{_esc(reason)}</p>"
        "</div>"
        for label, state, reason in limitations
    )
    # J81: one line per persisted reading. The two statements are printed in full, and the
    # field statement is NOT given a chip: a chip is an availability verdict, and this layer
    # has none to give about a task's own field or about what the evidence establishes.
    reading_items = "".join(
        '<div class="blocker">'
        f'<div class="head"><h3>{_esc(task)}</h3></div>'
        f'<p class="meta">{_esc(field)}</p>'
        f"<p>{_esc(evidence)}</p>"
        "</div>"
        for task, field, evidence in recorded_readings
    )
    # STAGE 3: the source-evidence quality of every extracted value the current reading carries,
    # grouped by the connection that stated it. The STATUS and the qualification are the
    # composition's OWN — this layer escapes and prints them, and decides nothing about either; a
    # value nobody has compared prints as NOT_EVALUATED, never as verified.
    evidence_groups: dict[str, list[tuple[str, str, str, str]]] = {}
    for package_id, field, status, qualification, reason in evidence_quality:
        evidence_groups.setdefault(package_id, []).append((field, status, qualification, reason))
    evidence_items = "".join(
        '<div class="blocker">'
        f'<div class="head"><h3>{_esc(package_id)}</h3></div>'
        + "".join(
            # STAGE 4F — the diagnostic beside the status, printed ONLY where one exists: a
            # compared value carries no failure reason, and the reason never restates the status.
            f'<p class="meta">{_esc(field)}: <b>{_esc(status)}</b>'
            + (f' <span class="note">({_esc(reason)})</span>' if reason else "")
            + "</p>"
            f"<p>{_esc(qualification)}</p>"
            for field, status, qualification, reason in fields
        )
        + "</div>"
        for package_id, fields in evidence_groups.items()
    )
    # STAGE 4C: the MEMBER-addressed evidence, grouped by the member's own mark. These are the
    # fields a MEMBER states — bolt group and assembly reference — and they are printed apart from
    # the connection rows above, because a member's status is not a connection's and the two
    # addresses are not interchangeable. As above, this layer escapes and prints; it decides
    # nothing about a status.
    member_groups: dict[str, list[tuple[str, str, str, str]]] = {}
    for mark, field, status, qualification, reason in member_evidence:
        member_groups.setdefault(mark, []).append((field, status, qualification, reason))
    member_items = "".join(
        '<div class="blocker">'
        f'<div class="head"><h3>{_esc(mark)}</h3></div>'
        + "".join(
            f'<p class="meta">{_esc(field)}: <b>{_esc(status)}</b>'
            + (f' <span class="note">({_esc(reason)})</span>' if reason else "")
            + "</p>"
            f"<p>{_esc(qualification)}</p>"
            for field, status, qualification, reason in fields
        )
        + "</div>"
        for mark, fields in member_groups.items()
    )
    body = (
        "<main>"
        + _backlink(action_prefix)
        + "<header class=\"masthead\">"
        + '<div class="brand">SteelSpec production review</div>'
        + f"<h1>{_esc(heading)}</h1>"
        + masthead_meta
        + "</header>"
        + refusal
        + "<h2>Project</h2>"
        + (f'<div class="card"><dl class="kv">{identity_body}</dl></div>' if identity_body
           else '<div class="card"><p class="note">Not stated.</p></div>')
        + "<h2>Extraction coverage</h2>"
        + (f'<div class="card"><dl class="kv">{coverage_body}</dl></div>' if coverage_body
           else '<div class="card"><p class="note">Nothing was reconstructed, so no coverage '
                "is stated.</p></div>")
        + f'<p class="note">Extraction runs: {_esc(runs)}</p>'
        + queue
        + "<h2>Actions</h2>"
        + (f'<div class="card">{limit_items}</div>' if limit_items
           else '<div class="card"><p class="note">No action applies: nothing was '
                "reconstructed and nothing is recorded.</p></div>")
        + "<h2>Recorded review state</h2>"
        + f'<p class="big">{_esc(persisted_code)}</p>'
        + f'<p class="note">Recorded revisions: {_esc(revisions)}</p>'
        + recorded_body
        # J81: the recorded band's evidence half, printed only where there are persisted
        # readings to print. Nothing is stated about a project that recorded none — the
        # absence is already stated above, in the store's own words.
        + (
            "<h2>Recorded field readings</h2>"
            '<p class="note">One line per persisted task: the field the task itself states, '
            "beside the candidate its own item's recorded address establishes. The two are "
            "reported separately and neither is derived from the other.</p>"
            f'<div class="card">{reading_items}</div>'
            if reading_items else ""
        )
        # STAGE 3: the evidence quality of the CURRENT reading. Nothing is stated for a project
        # whose reading nobody recorded expectations for beyond the status each value carries —
        # NOT_EVALUATED is itself the statement, and it is never rendered as a verification.
        + (
            "<h2>Source-evidence quality</h2>"
            '<p class="note">For every extracted value the review presents, whether a recorded '
            "comparison of it against the source exists and what that comparison found. "
            "NOT_EVALUATED means nobody has compared it; it is not a verification. These are "
            "statements about EVIDENCE, not about the engineering.</p>"
            f'<div class="card">{evidence_items}</div>'
            if evidence_items else ""
        )
        # STAGE 4C: the member-addressed half, printed only where the review presents members.
        + (
            "<h2>Member evidence</h2>"
            '<p class="note">For each member the reading carries, whether a recorded comparison '
            "exists for the fields a member states — its bolt group and its assembly reference — "
            "and what that comparison found. These are the member's OWN fields, resolved at the "
            "member's own mark and page: they are not the connection's, and the two addresses "
            "are never interchangeable. NOT_EVALUATED means nobody has compared it.</p>"
            f'<div class="card">{member_items}</div>'
            if member_items else ""
        )
        + "</main>"
    )
    return _page(f"Review {heading}" if heading else "Review", body)


# --------------------------------------------------------------------------------------
# The annotation-evidence surface (J29) — the marks J28 read off a page, printed as the
# record states them. This layer prints and escapes; every sentence that says what the
# evidence IS comes from the composition as data, so no engineering claim is made here.
# --------------------------------------------------------------------------------------
_ANNOTATION_EVIDENCE_ABSENT = '<span class="note">(not stated)</span>'

# The recorded fields, in the order the table prints them. They are J28's own names:
# nothing here renames a value, and nothing here adds one.
_ANNOTATION_EVIDENCE_HEADERS = (
    "mark_candidate",
    "mark_readable",
    "annotation_x",
    "annotation_y",
    "operator_count",
    "duplicate_operator_count",
    "schedule_row_candidate",
    "tag_box_present",
    "leader_present",
)


def _annotation_evidence_rows(occurrences):
    """One row per occurrence: the recorded fields, then the reading itself.

    The cells are read in the same order as `_ANNOTATION_EVIDENCE_HEADERS`. A field the
    record does not state is printed as absent rather than as a blank cell, so "the
    record says nothing" never looks like "the record says nothing here either".
    """
    return "".join(
        "<tr>"
        + "".join(
            f"<td>{_esc(cell) if cell is not None else _ANNOTATION_EVIDENCE_ABSENT}</td>"
            for cell in (
                occurrence.mark_candidate,
                occurrence.mark_readable,
                occurrence.annotation_x,
                occurrence.annotation_y,
                occurrence.operator_count,
                occurrence.duplicate_operator_count,
                occurrence.schedule_row_candidate,
                occurrence.tag_box_present,
                occurrence.leader_present,
            )
        )
        + "<td>"
        + "<details><summary>record</summary>"
        + f"<pre>{_esc(occurrence.evidence_json)}</pre>"
        + f"<pre>{_esc(occurrence.rule_set_json)}</pre>"
        + "</details>"
        + f'<p class="note">version {_esc(occurrence.extractor_version)} ·'
        + f' read {_esc(occurrence.extracted_at)}</p>'
        + f'<p class="note">page sha256 {_esc(occurrence.source_pdf_sha256)}</p>'
        + "</td>"
        + "</tr>"
        for occurrence in occurrences
    )


def render_annotation_evidence_page(review, *, action_prefix=""):
    """One project's recorded PDF annotation evidence, as a page.

    Everything printed is the record's own, under the name it was recorded with, and a
    field the record does not state is printed as absent. The page selector is links
    only: this surface has no input, no form and no control that could change anything.
    """
    boundary = "".join(f"<p>{_esc(sentence)}</p>" for sentence in review.boundary)
    showing = (
        f"page {_esc(review.page_filter)}" if review.page_filter is not None else "every page"
    )
    state = (
        '<section class="card attention-banner banner">'
        '<div class="banner-label">Annotation evidence</div>'
        f'<p class="big">{_esc(review.state_code)}</p>'
        f"<p>{_esc(review.state_detail)}</p>"
        "</section>"
    )
    if review.pages:
        selector = '<p><a href="annotations">All pages</a> · ' + " ".join(
            f'<a href="?page={page}">{_esc(page)}</a>' for page in review.pages
        ) + "</p>"
    else:
        selector = '<p class="note">No page of this project has recorded evidence.</p>'
    stats = (
        _stat("Recorded occurrences", review.total_occurrences)
        + _stat("Shown", review.shown_occurrences)
        + _stat("Pages with evidence", len(review.pages))
        + _stat("Drawings shown", len(review.groups))
    )
    groups = "".join(
        "<section>"
        f'<h2>Drawing {_esc(group.drawing_id)} · page {_esc(group.page_number)}</h2>'
        f'<p class="note">{_esc(len(group.occurrences))} recorded occurrence(s) stand '
        "for this page.</p>"
        '<table class="evidence"><thead><tr>'
        + "".join(f"<th>{_esc(header)}</th>" for header in _ANNOTATION_EVIDENCE_HEADERS)
        + "<th>record</th></tr></thead><tbody>"
        + _annotation_evidence_rows(group.occurrences)
        + "</tbody></table>"
        + "</section>"
        for group in review.groups
    )
    body = (
        "<main>"
        + _backlink(action_prefix)
        + '<header class="masthead">'
        + '<div class="brand">SteelSpec production review</div>'
        + f"<h1>{_esc(review.project_id)}</h1>"
        + f'<p class="meta">PDF annotation evidence · showing {showing}</p>'
        + "</header>"
        + state
        + "<h2>What this page is</h2>"
        + f'<div class="card">{boundary}</div>'
        + "<h2>Recorded</h2>"
        + f'<div class="summary">{stats}</div>'
        + "<h2>Pages</h2>"
        + f'<div class="card">{selector}</div>'
        + "<h2>Occurrences</h2>"
        + (groups or '<p class="note">No occurrence is shown.</p>')
        + "</main>"
    )
    return _page(f"Annotation evidence {review.project_id}", body)


# --------------------------------------------------------------------------------------
# The reviewer evidence surface (J63B) — one project's members and connection
# requirements, with the catalogue answer, the identity resolution and the readiness
# diagnostic beside the source evidence.
#
# EVERYTHING PRINTED IS THE RECORD'S OWN, under the name the record gave it, and a field
# the record does not state is printed as absent. The readiness remedy is shown as the
# DIAGNOSTIC it is, beside the evidence — it is not a control and it is not a gate, so no
# form, no action and no write exists anywhere on this page.
# --------------------------------------------------------------------------------------
_REQUIREMENT_STATE_TONES = {
    "RECORDED": "chip-verified",
    "CAPTURED": "chip-neutral",
    "MISSING": "chip-attention",
}


def _member_evidence_rows(members):
    for member in members:
        resolution = member.resolution or "(none)"
        answer = member.catalogue_name or (
            f"{member.alternative_name} (offered, refused as identity)"
            if member.alternative_name else "(no catalogue answer)"
        )
        # The all-pages membership, spelled out: state, reason, and the pages that support it.
        provenance = " · " + ", ".join(member.assembly_provenance) \
            if member.assembly_provenance else ""
        membership = member.assembly_state \
            + (f" ({member.assembly_reason})" if member.assembly_reason else "") + provenance
        yield (
            "<tr>"
            f'<td>{_esc(member.mark)}</td>'
            f'<td>{_esc(member.section_token)}</td>'
            f'<td>{_esc(member.source_page)}</td>'
            f'<td>{_esc(member.assembly_reference or "not stated")}</td>'
            f'<td>{_esc(membership)}</td>'
            f'<td>{_esc(member.length_mm)}</td>'
            f'<td>{_esc(resolution)}</td>'
            f'<td>{_esc(answer)}</td>'
            f'<td>{_chip(member.remedy)}</td>'
            "</tr>"
        )


def _requirement_evidence_rows(requirements):
    for requirement in requirements:
        value = requirement.recorded_value if requirement.recorded_value is not None \
            else requirement.current_value
        options = ", ".join(str(option) for option in requirement.allowed_options) or "—"
        yield (
            "<tr>"
            f'<td>{_esc(requirement.title)}</td>'
            f'<td>{_esc(requirement.field)}</td>'
            f'<td>{_chip(requirement.state)}</td>'
            f'<td>{_esc(value)}</td>'
            f'<td>{_esc(options)}</td>'
            f'<td>{_esc(requirement.source)}</td>'
            "</tr>"
        )


_DECISION_TONES = {
    "RESOLVED_DOCUMENT": "chip-verified",
    "RESOLVED_HUMAN": "chip-attention",
    "UNRESOLVED": "chip-neutral",
    "REJECTED": "chip-error",
}


def _recorded_decisions_section(evidence):
    """J63E1 — the section-identity decisions a human has recorded, as a read-only table.

    Nothing here is a control: no form, no field, no action. A RESOLVED_HUMAN decision is
    labelled as a human decision, never as authoritative verification, and an unresolved or
    rejected decision is shown as exactly that.
    """
    decisions = getattr(evidence, "decisions", ())
    if not decisions:
        return (
            "<h2>Recorded section-identity decisions</h2>"
            '<div class="card">'
            '<p class="note">No section-identity decision is recorded for this project. A '
            "member whose captured section is not an exact catalogue section remains unresolved; "
            "the captured token is never replaced, converted or inferred here.</p>"
            "</div>"
        )
    in_force = getattr(evidence, "active_decisions", frozenset())
    rows = "".join(
        "<tr>"
        f"<td>{_esc(d.member_mark)}</td>"
        f"<td>{_esc(d.member_id) if d.member_id is not None else 'legacy (mark-scoped)'}</td>"
        f"<td>{_esc(d.decision_sequence)}</td>"
        f"<td>{_esc(d.supersedes_decision_id) if d.supersedes_decision_id else ''}</td>"
        f"<td>{_esc(d.drawing_token)}</td>"
        f"<td>{_chip(d.decision_kind)}</td>"
        f"<td>{_esc(d.resolved_section_name)}</td>"
        f"<td>{_chip('In force' if d.active_key in in_force else 'Superseded')}</td>"
        f"<td>{_esc(d.review_revision)}</td>"
        f"<td>{_esc(d.provenance)}</td>"
        f"<td>{_esc(d.rationale)}</td>"
        f"<td>{_esc(d.reviewer)}</td>"
        f"<td>{_esc(d.recorded_at)}</td>"
        f"<td>{_esc(d.evidence_document_id)}</td>"
        f"<td>{_esc(d.evidence_page)}</td>"
        "</tr>"
        for d in decisions
    )
    return (
        "<h2>Recorded section-identity decisions</h2>"
        '<div class="card">'
        '<p class="note">The HIGHEST decision_sequence for a member is IN FORCE; a scoped '
        "correction names the decision it supersedes, and every earlier row is kept as "
        "superseded history. Legacy (mark-scoped) rows are ordered by review revision, exactly "
        "as before. A RESOLVED_DOCUMENT decision was read from a source document. A "
        "RESOLVED_HUMAN decision is a HUMAN decision, not independent authoritative "
        "verification. This table is a record, not a control.</p>"
        '<table class="evidence"><thead><tr>'
        "<th>Mark</th><th>Member</th><th>Sequence</th><th>Supersedes</th>"
        "<th>Drawing token</th><th>Decision</th><th>Resolved section</th>"
        "<th>State</th><th>Revision</th><th>Provenance</th><th>Rationale</th><th>Reviewer</th>"
        "<th>Recorded</th><th>Evidence document</th><th>Page</th>"
        f"</tr></thead><tbody>{rows}</tbody></table></div>"
    )


def _recorded_mark_identity_decisions_section(evidence):
    """7L-T — the mark-identity decisions a human has recorded, as a read-only table.

    The CANDIDATE spellings are printed verbatim and the canonical mark is reported as the
    decision's own answer. Nothing here is a control, and an absent record is stated as
    absent rather than silently omitted: a spelling collision stays visible as unresolved.
    """
    decisions = getattr(evidence, "mark_identities", ())
    if not decisions:
        return (
            "<h2>Recorded mark-identity decisions</h2>"
            '<div class="card">'
            '<p class="note">No mark-identity decision is recorded for this project. A spelling '
            "collision in the captures is reported as a spelling variant and is never merged; "
            "the captured spellings stay exactly as they were read.</p>"
            "</div>"
        )
    rows = "".join(
        "<tr>"
        f"<td>{_esc(', '.join(d.candidate_marks))}</td>"
        f"<td>{_chip(d.decision_kind)}</td>"
        f"<td>{_esc(_schedule_value(d.canonical_mark))}</td>"
        f"<td>{_esc(d.review_revision)}</td>"
        f"<td>{_esc(d.provenance)}</td>"
        f"<td>{_esc(d.rationale)}</td>"
        f"<td>{_esc(d.reviewer)}</td>"
        f"<td>{_esc(d.recorded_at)}</td>"
        f"<td>{_esc(d.evidence_document_id)}</td>"
        f"<td>{_esc(d.evidence_page)}</td>"
        "</tr>"
        for d in decisions
    )
    return (
        "<h2>Recorded mark-identity decisions</h2>"
        '<div class="card">'
        '<p class="note">The candidate spellings are the captures\' own, verbatim. A '
        "RESOLVED decision names which of those spellings is one member; a RESOLVED_DOCUMENT "
        "decision was read from a source document, and a RESOLVED_HUMAN decision is a HUMAN "
        "decision, not independent authoritative verification. Newest revision first; this "
        "table is a record, not a control.</p>"
        '<table class="evidence"><thead><tr>'
        "<th>Captured spellings</th><th>Decision</th><th>Canonical mark</th><th>Revision</th>"
        "<th>Provenance</th><th>Rationale</th><th>Reviewer</th><th>Recorded</th>"
        "<th>Evidence document</th><th>Page</th>"
        f"</tr></thead><tbody>{rows}</tbody></table></div>"
    )


def _recorded_membership_decisions_section(evidence):
    """7L-U — the assembly-membership decisions a human has recorded, as a read-only table.

    Every assembly reference the captures stated for the mark is printed BESIDE the approved
    one, so the disagreement the decision settled stays visible. Nothing here is a control,
    and an absent record is stated as absent: a conflicting membership stays unresolved.
    """
    decisions = getattr(evidence, "memberships", ())
    if not decisions:
        return (
            "<h2>Recorded assembly-membership decisions</h2>"
            '<div class="card">'
            '<p class="note">No assembly-membership decision is recorded for this project. A '
            "mark whose captured assembly references disagree remains UNRESOLVED / "
            "CONFLICTING_ASSEMBLY; nothing here chooses between them.</p>"
            "</div>"
        )
    rows = "".join(
        "<tr>"
        f"<td>{_esc(d.member_mark)}</td>"
        f"<td>{_esc(', '.join(d.captured_references))}</td>"
        f"<td>{_chip(d.decision_kind)}</td>"
        f"<td>{_esc(_schedule_value(d.approved_assembly_reference))}</td>"
        f"<td>{_esc(d.review_revision)}</td>"
        f"<td>{_esc(d.provenance)}</td>"
        f"<td>{_esc(d.rationale)}</td>"
        f"<td>{_esc(d.reviewer)}</td>"
        f"<td>{_esc(d.recorded_at)}</td>"
        f"<td>{_esc(d.evidence_document_id)}</td>"
        f"<td>{_esc(d.evidence_page)}</td>"
        "</tr>"
        for d in decisions
    )
    return (
        "<h2>Recorded assembly-membership decisions</h2>"
        '<div class="card">'
        '<p class="note">The captured references are every assembly the sources stated for the '
        "mark, verbatim, and are never reduced to the approved value. A RESOLVED decision "
        "settles a contested membership and never creates one. Newest revision first; this "
        "table is a record, not a control.</p>"
        '<table class="evidence"><thead><tr>'
        "<th>Mark</th><th>Captured references</th><th>Decision</th>"
        "<th>Approved assembly</th><th>Revision</th><th>Provenance</th><th>Rationale</th>"
        "<th>Reviewer</th><th>Recorded</th><th>Evidence document</th><th>Page</th>"
        f"</tr></thead><tbody>{rows}</tbody></table></div>"
    )


_POSITION_STATE_TONES = {
    "SUPPLIED": "chip-attention",
    "UNRESOLVED": "chip-neutral",
    # J63E6 — whether the placement is the one in force (highest revision AND on the frame in
    # force) or not. "Not in force" covers both causes; the Frame column shows which.
    "In force": "chip-verified",
    "Not in force": "chip-neutral",
}


def _coordinate_frame_section(evidence):
    """J63E6 — the project's declared coordinate frame, as a read-only card.

    The WHOLE declaration is shown, because a coordinate without the frame it is measured in
    cannot be read: origin, axes, units and handedness. The card states plainly that this is a
    human declaration and NOT engineer-verified, and names the source it rests on where one was
    cited — without claiming the source makes it authoritative.
    """
    frame = getattr(evidence, "frame", None)
    if frame is None:
        return (
            "<h2>Project coordinate frame</h2>"
            '<div class="card">'
            '<p class="note">No coordinate frame is in force for this project, so no supplied '
            "placement can be in force: a position whose numbers have no declared frame cannot "
            "be read. Declare the project frame before recording member positions.</p>"
            "</div>"
        )
    # J63E8 — the source document is shown as ITS OWN ROW states it: name, role, revision
    # label and the page the declaration was read from. A role is what the record says, never
    # proof that the frame is authoritative, and nothing is inferred when the document cannot
    # be resolved.
    document = getattr(evidence, "frame_source_document", None)
    if document is None:
        source_rows = (
            "<tr><th>Source document</th><td>—</td></tr>" if not frame.evidence_document_id
            else f'<tr><th>Source document</th><td>document {_esc(frame.evidence_document_id)} '
                 "(this document is not among the project's own rows)</td></tr>"
        )
    else:
        source_rows = (
            f"<tr><th>Source document</th><td>{_esc(document.get('file_name'))} "
            f"(id {_esc(document.get('id'))})</td></tr>"
            f"<tr><th>Document role</th><td>{_esc(document.get('role'))}</td></tr>"
            f"<tr><th>Document revision</th><td>{_esc(document.get('revision_label'))}</td></tr>"
        )
    source_rows += f"<tr><th>Source page</th><td>{_esc(frame.evidence_page)}</td></tr>"
    return (
        "<h2>Project coordinate frame</h2>"
        '<div class="card">'
        '<p class="note">This frame is a HUMAN DECLARATION of the origin, axes and conventions '
        "the millimetre values are measured in. It is NOT engineering verification: nothing "
        "checks that it matches the drawing's datum, and citing a source document does not make "
        "it authoritative.</p>"
        '<table class="meta"><tbody>'
        f"<tr><th>Name</th><td>{_esc(frame.name)}</td></tr>"
        f"<tr><th>Frame revision</th><td>{_esc(frame.frame_revision)}</td></tr>"
        f"<tr><th>Origin (0,0,0)</th><td>{_esc(frame.origin_description)}</td></tr>"
        f"<tr><th>+X axis</th><td>{_esc(frame.x_axis_description)}</td></tr>"
        f"<tr><th>+Y axis</th><td>{_esc(frame.y_axis_description)}</td></tr>"
        f"<tr><th>+Z axis</th><td>{_esc(frame.z_axis_description)}</td></tr>"
        f"<tr><th>Units</th><td>{_esc(frame.units)} (translation), "
        f"{_esc(frame.rotation_units)} (rotation)</td></tr>"
        f"<tr><th>Handedness</th><td>{_esc(frame.handedness)}</td></tr>"
        f"<tr><th>Declared by</th><td>{_esc(frame.declared_by)}</td></tr>"
        f"<tr><th>Declared at</th><td>{_esc(frame.declared_at)}</td></tr>"
        + source_rows
        + f"<tr><th>Rationale</th><td>{_esc(frame.rationale)}</td></tr>"
        "</tbody></table></div>"
    )


def _recorded_positions_section(evidence):
    """J63E2 — the placement decisions a human has recorded, as a read-only table.

    Nothing here is a control. A SUPPLIED placement is labelled a HUMAN decision and its frame
    is printed, because a coordinate without the frame it is measured in cannot be read; an
    UNRESOLVED one is shown as exactly that, with no coordinates.
    """
    positions = getattr(evidence, "positions", ())
    if not positions:
        return ""
    in_force = getattr(evidence, "active_positions", frozenset())
    frame = getattr(evidence, "frame", None)
    current_id = getattr(frame, "frame_id", None) if frame is not None else None

    def _frame_cell(frame_id):
        if frame_id is None:
            return "—"
        return "in force" if frame_id == current_id else f"not in force ({_esc(frame_id)})"

    rows = "".join(
        "<tr>"
        f"<td>{_esc(p.member_mark)}</td>"
        f"<td>{_chip(p.decision_state)}</td>"
        f"<td>{_chip('In force' if (p.member_mark, p.review_revision) in in_force else 'Not in force')}</td>"
        f"<td>{_esc(p.review_revision)}</td>"
        f"<td>{_frame_cell(p.frame_id)}</td>"
        f"<td>{_esc(p.x_mm)}</td>"
        f"<td>{_esc(p.y_mm)}</td>"
        f"<td>{_esc(p.z_mm)}</td>"
        f"<td>{_esc(p.rotation_x_deg)}</td>"
        f"<td>{_esc(p.rotation_y_deg)}</td>"
        f"<td>{_esc(p.rotation_z_deg)}</td>"
        f"<td>{_esc(p.provenance)}</td>"
        f"<td>{_esc(p.rationale)}</td>"
        f"<td>{_esc(p.reviewer)}</td>"
        f"<td>{_esc(p.recorded_at)}</td>"
        "</tr>"
        for p in positions
    )
    return (
        "<h2>Recorded placement decisions</h2>"
        '<div class="card">'
        '<p class="note">The HIGHEST revision recorded for a mark is IN FORCE; every earlier '
        "row is kept as superseded history and supplies nothing. An UNRESOLVED decision "
        "supplies NO coordinates. Millimetres and degrees, in the frame the reviewer DECLARED "
        "— this model stores no origin, datum or grid of its own, so a coordinate without its "
        "frame is uninterpretable, and a frame that disagrees with another member's is NOT "
        "verified to be the same frame. A SUPPLIED placement is a HUMAN decision, not "
        "independent engineering verification, and it is not a claim that the member is ready: "
        "7Q and 7AA still decide. This table is a record, not a control.</p>"
        '<table class="evidence"><thead><tr>'
        "<th>Mark</th><th>Placement</th><th>State</th><th>Revision</th><th>Frame</th>"
        "<th>x (mm)</th><th>y (mm)</th><th>z (mm)</th>"
        "<th>rx (°)</th><th>ry (°)</th><th>rz (°)</th><th>Provenance</th>"
        "<th>Rationale</th><th>Reviewer</th><th>Recorded</th>"
        f"</tr></thead><tbody>{rows}</tbody></table></div>"
    )


def _schedule_value(value) -> str:
    """One schedule value as text. An absent value is stated as absent, never zeroed."""
    if value is None:
        return "not stated"
    if isinstance(value, bool):
        return str(value)
    if isinstance(value, float):
        return f"{value:g}"
    return str(value)


def _source_statements_cell(statements) -> str:
    """The schedule row's own source statements, as a read-only disclosure.

    These are the statements the schedule carries for THIS assembly, with the drawing and
    page each was read from. They are shown verbatim; a row that carries none says so.
    """
    if not statements:
        return "—"
    items = "".join(f"<p>{_esc(statement)}</p>" for statement in statements)
    return (
        f"<details><summary>{len(statements)} source statement(s)</summary>{items}</details>"
    )


def _assembly_schedule_section(evidence):
    """STAGE 7L-X — the requested assembly's composed schedule, READ-ONLY.

    This is the same composition the reviewed resolution route uses: the project's recorded
    readings plus its APPROVED decisions. It says what the evidence and decisions state and
    nothing more — a COMPLETE schedule is not a drawing, an approval or a release. The section
    is present only when the caller requested an assembly, and unavailable evidence is its own
    stated state rather than an empty or complete schedule.
    """
    view = getattr(evidence, "assembly_schedule", None)
    if view is None:
        return ""

    heading = f"<h2>Assembly schedule — {_esc(view.requested_assembly)}</h2>"
    if view.unavailable:
        return (
            heading
            + '<div class="card">'
            + '<p class="note">The project’s recorded evidence could not be composed into a '
              "schedule. This is <strong>unavailable</strong> evidence — not an empty assembly "
              "and not a complete one — and no schedule is stated from it.</p>"
            + '<table class="meta"><tbody>'
            + f"<tr><th>Requested assembly</th><td>{_esc(view.requested_assembly)}</td></tr>"
            + f"<tr><th>Unavailable code</th><td>{_esc(view.unavailable_code)}</td></tr>"
            + f"<tr><th>Detail</th><td>{_esc(view.unavailable_detail)}</td></tr>"
            + "</tbody></table></div>"
        )

    schedule = view.schedule
    rows = []
    for row in schedule.rows:
        tokens = ", ".join(row.drawing_tokens) or row.mark
        conflicts = "; ".join(row.conflicts) or "—"
        unresolved = "; ".join(row.unresolved_conflicts) or "—"
        rows.append(
            "<tr>"
            f"<td>{_esc(tokens)}</td>"
            f"<td>{_esc(_schedule_value(row.section))}</td>"
            f"<td>{_esc(_schedule_value(row.approved_section))}</td>"
            f"<td>{_esc(_schedule_value(row.length_mm))}</td>"
            f"<td>{_esc(_schedule_value(row.quantity))}</td>"
            f"<td>{_esc(row.membership_state)}</td>"
            f"<td>{_esc(row.membership_reason)}</td>"
            f"<td>{_esc(', '.join(row.stated_assemblies) or 'not stated')}</td>"
            f"<td>{_esc(_schedule_value(row.approved_membership))}</td>"
            f"<td>{_source_statements_cell(row.statements)}</td>"
            f"<td>{_esc(conflicts)}</td>"
            f"<td>{_esc(unresolved)}</td>"
            "</tr>"
        )
    variants = "; ".join(" / ".join(group) for group in schedule.spelling_variants) or "none"
    return (
        heading
        + '<div class="card">'
        + '<p class="note">This is the schedule the recorded sources and APPROVED decisions '
          "state. It is not a drawing, an engineering approval or a release, and a COMPLETE "
          "schedule does not by itself permit a sheet to be issued.</p>"
        + '<table class="meta"><tbody>'
        + f"<tr><th>Schedule state</th><td>{_esc(schedule.state)}</td></tr>"
        + f"<tr><th>Marks</th><td>{_esc(', '.join(schedule.marks) or 'none')}</td></tr>"
        + f"<tr><th>Spelling variants</th><td>{_esc(variants)}</td></tr>"
        + "</tbody></table>"
        + '<table class="evidence"><thead><tr>'
        + "<th>Mark / captured token(s)</th><th>Captured section</th><th>Approved section</th>"
        + "<th>Length (mm)</th><th>Qty</th><th>Membership (source)</th><th>Reason</th>"
        + "<th>Stated assemblies</th><th>Approved membership</th>"
        + "<th>Source statements</th><th>Conflicts</th><th>Unresolved conflicts</th>"
        + "</tr></thead><tbody>"
        + ("".join(rows) or '<tr><td colspan="12" class="note">The evidence states no member '
                            'for this assembly.</td></tr>')
        + "</tbody></table></div>"
    )


def render_reviewer_evidence_page(evidence, *, action_prefix=""):
    """One project's reviewer evidence, as a page — a viewer, with no form and no action.

    The refusal, when the reading could not be reconstructed, is rendered as its own
    state (J24A's own code and detail verbatim) rather than swallowed; the members and
    requirements are then shown only to the extent the record supports them.
    """
    boundary = "".join(f"<p>{_esc(sentence)}</p>" for sentence in evidence.boundary)
    identity = "".join(
        f"<tr><th>{_esc(label)}</th><td>{_esc(value)}</td></tr>"
        for label, value in evidence.identity
    )
    coverage = "".join(
        f'<div class="stat"><strong>{_esc(value)}</strong><span>{_esc(label)}</span></div>'
        for label, value in evidence.coverage
    )
    provenance = evidence.provenance
    provenance_rows = (
        f"<tr><th>Source kind</th><td>{_esc(provenance.source_kind)}</td></tr>"
        f"<tr><th>Version status</th><td>{_esc(provenance.identity_status)}</td></tr>"
        f'<tr><th>Content digest</th><td class="ref">{_esc(provenance.reference_data_digest)}</td></tr>'
    )
    if provenance.missing:
        provenance_rows += (
            f'<tr><th>Not stated</th><td>{_esc(", ".join(provenance.missing))}</td></tr>'
        )
    refusal = ""
    if evidence.refusal_code:
        refusal = (
            '<section class="card attention-banner banner">'
            '<div class="banner-label">Reading not reconstructed</div>'
            f'<p class="big">{_esc(evidence.refusal_code)}</p>'
            f"<p>{_esc(evidence.refusal_detail)}</p>"
            "</section>"
        )
    limitations = "".join(f"<p>{_esc(text)}</p>" for text in evidence.limitations)

    cards = []
    for connection in evidence.connections:
        members = "".join(_member_evidence_rows(connection.members)) or (
            '<tr><td colspan="9" class="note">No source member is referenced by this '
            "connection.</td></tr>"
        )
        requirements = "".join(_requirement_evidence_rows(connection.requirements)) or (
            '<tr><td colspan="6" class="note">This connection has no review requirement.'
            "</td></tr>"
        )
        cards.append(
            "<section class=\"card\">"
            f'<h3>{_esc(connection.connection_id) or _esc(connection.package_id)}</h3>'
            '<table class="meta"><tbody>'
            f"<tr><th>Contract item</th><td>{_esc(connection.package_id)}</td></tr>"
            f"<tr><th>Detail reference</th><td>{_esc(connection.detail_reference)}</td></tr>"
            f"<tr><th>Source drawing</th><td>{_esc(connection.source_drawing)}</td></tr>"
            f"<tr><th>Source page</th><td>{_esc(connection.source_page)}</td></tr>"
            f"<tr><th>Decision</th><td>{_esc(connection.decision)}</td></tr>"
            "</tbody></table>"
            "<h4>Members</h4>"
            '<table class="evidence"><thead><tr>'
            "<th>Mark</th><th>Source token</th><th>Page</th>"
            "<th>Assembly (source)</th><th>Membership</th><th>Length (mm)</th>"
            "<th>Resolution</th><th>Catalogue answer</th><th>Readiness</th>"
            f"</tr></thead><tbody>{members}</tbody></table>"
            "<h4>Review requirements</h4>"
            '<table class="evidence"><thead><tr>'
            "<th>Requirement</th><th>Field</th><th>State</th><th>Value</th>"
            "<th>Allowed options</th><th>Source</th>"
            f"</tr></thead><tbody>{requirements}</tbody></table>"
            "</section>"
        )

    # The REQUESTED-assembly membership view, only when the caller asked about one assembly. It
    # says what the source supports and nothing more: an assembly with no EXPLICIT mark is NOT a
    # verified empty assembly.
    assembly = ""
    assembly_view = getattr(evidence, "assembly_membership", None)
    if assembly_view is not None:
        assembly_rows = []
        for member in assembly_view.members:
            observed = ", ".join(member.observed_references) or "not stated"
            supported = ", ".join(member.provenance) or "—"
            assembly_rows.append(
                "<tr>"
                f"<td>{_esc(member.mark)}</td>"
                f"<td>{_esc(assembly_view.requested_assembly)}</td>"
                f"<td>{_esc(observed)}</td>"
                f"<td>{_esc(member.state)}</td>"
                f"<td>{_esc(member.reason)}</td>"
                f"<td>{_esc(supported)}</td>"
                "</tr>"
            )
        assembly = (
            "<h2>Assembly membership</h2>"
            '<div class="card">'
            f'<p class="note">{_esc(assembly_view.note)}</p>'
            '<table class="evidence"><thead><tr>'
            "<th>Mark</th><th>Requested assembly</th><th>Observed (source)</th>"
            "<th>Classification</th><th>Reason</th><th>Provenance</th>"
            "</tr></thead><tbody>"
            + ("".join(assembly_rows)
               or '<tr><td colspan="6" class="note">No captured mark to classify.</td></tr>')
            + "</tbody></table></div>"
        )

    body = (
        "<main>"
        + _backlink(action_prefix)
        + '<header class="masthead">'
        + '<div class="brand">SteelSpec production review</div>'
        + f"<h1>{_esc(evidence.project_id)}</h1>"
        + '<p class="meta">Reviewer evidence — members and connection requirements</p>'
        + "</header>"
        + refusal
        + "<h2>What this page is</h2>"
        + f'<div class="card">{boundary}</div>'
        + "<h2>Reading</h2>"
        + f'<div class="card"><table class="meta"><tbody>{identity}</tbody></table></div>'
        + (f'<div class="summary">{coverage}</div>' if coverage else "")
        + "<h2>Reference data provenance</h2>"
        + f'<div class="card"><p>{_esc(provenance.statement)}</p>'
        + f'<table class="meta"><tbody>{provenance_rows}</tbody></table></div>'
        + "<h2>Connections</h2>"
        + ("".join(cards) or '<p class="note">No connection is shown.</p>')
        + assembly
        + _assembly_schedule_section(evidence)
        + _recorded_decisions_section(evidence)
        + _recorded_mark_identity_decisions_section(evidence)
        + _recorded_membership_decisions_section(evidence)
        + _coordinate_frame_section(evidence)
        + _recorded_positions_section(evidence)
        + ("<h2>Limitations</h2><div class=\"card\">" + limitations + "</div>" if limitations else "")
        + "</main>"
    )
    return _page(f"Reviewer evidence {evidence.project_id}", body)


# --------------------------------------------------------------------------------------
# The page-exception surface (J18) — the pages of one drawing set whose response
# could not be read, and the one action a human may take on each of them.
#
# The record's own two lines are printed verbatim, the record's own refusal code
# is printed when it could not be listed, and a Retry control is rendered ONLY on
# a page whose own view carries the retry action. Nothing here reads, retries or
# decides: rendering this page is not an action, and no control exists that the
# view did not carry for that exact page.
# --------------------------------------------------------------------------------------
def _backlink(action_prefix: str) -> str:
    """The surface's own back link.

    Empty prefix -> `/`, which is what the internal review UI's root route is and
    what every page here has always rendered. A prefix names the surface's own
    root, so a page served from a mounted production path links back into that
    path instead of to a route it does not own.
    """
    return f'<p class="backlink"><a href="{_esc(action_prefix) or "/"}">&#8592; Back to project</a></p>'


def _page_exception_notice(notice):
    """The result of the retry a human just requested, as the view reported it.

    The tone comes from J17's own `resolved`: green only when J17 said the page
    stopped being a failure, red when it said the page still is, neutral when it
    said nothing at all — which covers both a refusal and a request that was only
    accepted. The state is always printed, so a refusal reads as the code it was
    refused with, and a request that has not been read yet reads as exactly that.
    """
    if notice is None:
        return ""
    if notice.resolved is True:
        tone = "success-banner"
    elif notice.resolved is False:
        tone = "fail-banner"
    else:
        tone = "attention-banner"
    page = (
        f'<p class="note">Page: {notice.page_number}</p>'
        if notice.page_number is not None else ""
    )
    return (
        f'<section class="card {tone} banner">'
        '<div class="banner-label">Retry result</div>'
        f'<p class="big">{_esc(notice.state_label)}</p>'
        f"<p>{_esc(notice.detail)}</p>"
        f'<p class="note">Result state: {_esc(notice.state)}</p>'
        f"{page}"
        "</section>"
    )


def _page_exception_card(exception, action_prefix=""):
    """One unread page: what it is, what state it is in, why — and the Retry
    control its own view offers, named for that page.

    `action_prefix` is where THIS surface is mounted (J19). It is empty for the
    internal review UI, whose own routes are the ones the controls name, and it
    is the production review surface's own path when the same page is served
    from the authenticated production route — so the Retry control posts to the
    surface that rendered it rather than to a route that does not exist there.
    """
    controls = []
    for action in exception.actions:
        if action.action == ACTION_RETRY_PAGE:
            controls.append(
                f'<form method="post" action="{_esc(action_prefix)}/pages/{exception.page_number}/retry">'
                f'<button class="btn btn-primary">{_esc(action.label)}</button></form>'
            )
        else:
            controls.append(f'<span class="note">{_esc(action.label)}</span>')
    return (
        '<section class="card attention-banner banner">'
        f'<div class="banner-label">Unread page {exception.page_number}</div>'
        f"<h3>{_esc(exception.type_label)}</h3>"
        f"<p>{_chip(exception.state_label)}</p>"
        f"<p>{_esc(exception.detail)}</p>"
        f'<p class="note">State: {_esc(exception.state)} · '
        f"Type: {_esc(exception.exception_type)}</p>"
        + (
            f'<p class="actions">{" ".join(controls)}</p>' if controls
            else '<p class="note">No action is available for this page right now.</p>'
        )
        + "</section>"
    )


def render_page_exceptions_page(view: PageExceptionListView, *, action_prefix: str = "") -> str:
    """Renders the page-exception surface from a PageExceptionListView alone:
    the project and the status it carries, what the record states, and per unread
    page the one action the view offers for that page.

    `action_prefix` says where this surface is mounted, so the page's one control
    and its back link name the surface that rendered it. It is empty for the
    internal review UI (whose own routes are named) and the production review
    surface's own path when the authenticated production route serves the same
    page. Nothing else about the page changes: the view is rendered exactly as
    the view model states it either way.
    """
    refusal = ""
    if view.record_refusal is not None:
        refusal = (
            '<section class="card fail-banner banner">'
            '<div class="banner-label">Record not listable</div>'
            f'<p class="big">{_esc(view.record_refusal)}</p>'
            + (f"<p>{_esc(view.record_refusal_message)}</p>"
               if view.record_refusal_message else "")
            + "</section>"
        )
    if view.exceptions:
        listing = "".join(_page_exception_card(e, action_prefix) for e in view.exceptions)
    elif view.record_refusal is None:
        # The record states no parse failure, and it states it — so the empty
        # list is a fact about the drawing set, not a missing answer.
        listing = (
            '<div class="card"><p class="note">No page of this drawing set is recorded as '
            "having failed to parse.</p></div>"
        )
    else:
        # A record that could not be listed states no page count and no page list;
        # showing an empty list here would present half of a contradiction as one.
        listing = ""
    meta = (
        f"Status {_chip(view.status_label)} · record not listable"
        if view.record_refusal is not None
        else f"Status {_chip(view.status_label)} · {len(view.exceptions)} unread page(s)"
    )
    body = (
        "<main>"
        f"{_backlink(action_prefix)}"
        '<header class="masthead">'
        '<div class="brand">Page exceptions</div>'
        f"<h1>{_esc(view.project_id or 'Unknown project')}</h1>"
        f'<p class="meta">{meta}</p>'
        "</header>"
        '<p class="note">Reading a page again is a request a human makes. Nothing on this page '
        "reads the drawing set, retries anything or decides anything by itself.</p>"
        + _page_exception_notice(view.notice)
        + refusal
        + (f"<h2>Unread pages</h2>{listing}" if listing else "")
        + "<h2>The record this list is read from</h2>"
        '<div class="card"><dl class="kv">'
        f"<dt>Coverage record</dt><dd>{_esc(view.coverage_line) or '&mdash;'}</dd>"
        f"<dt>Parse failures</dt><dd>{_esc(view.failures_line) or '&mdash;'}</dd>"
        "</dl></div>"
        f'<p class="note">{_esc(view.summary)}</p>'
        "</main>"
    )
    return _page("Page exceptions", body)


# --------------------------------------------------------------------------------------
# Message pages — stale refusals, refusals, unbound sessions.
# --------------------------------------------------------------------------------------
def render_message_page(
    title: str, message: str, *, refresh_form: bool = False, action_prefix: str = "",
) -> str:
    """A page that states one thing and offers one control, if any.

    `action_prefix` is the surface this page was served from (J19), exactly as
    for the page-exception surface: empty means the internal review UI's own
    routes, and a prefix means the mounted production surface's.
    """
    refresh = (
        f'<form method="post" action="{_esc(action_prefix)}/refresh">'
        '<button class="btn">Refresh review</button></form>'
        if refresh_form else ""
    )
    return _page(
        title,
        "<main class=\"msg-page\">"
        f"{_backlink(action_prefix)}"
        '<div class="card">'
        f"<h1>{_esc(title)}</h1><p>{_esc(message)}</p>{refresh}"
        "</div>"
        "</main>",
    )


def render_unbound_page() -> str:
    return _page(
        "SteelSpec review",
        "<main>"
        "<header class=\"masthead\">"
        '<div class="brand">SteelSpec review</div>'
        "<h1>Project review</h1>"
        "</header>"
        '<div class="card">'
        "<p>No review workflow is bound to this server session. Bind one through "
        "the existing workflow API to review it here.</p>"
        "</div>"
        "</main>",
    )
