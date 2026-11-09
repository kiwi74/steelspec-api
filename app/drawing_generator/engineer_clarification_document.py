"""M39 — engineer-facing clarification package (PDF and Markdown).

This is a professional clarification document, not a drawing and not an engineering approval.
It presents the M38 decisions with their original design evidence, the affected components and
connections, the exact unresolved information, and a response block for the responsible
structural engineer.
"""
from __future__ import annotations

import datetime
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen import canvas

__all__ = [
    "render_clarification_pdf",
    "write_clarification_markdown",
]

DARK = colors.HexColor("#1F2933")
MID = colors.HexColor("#52606D")
RED = colors.HexColor("#9B1C1C")
RULE = colors.HexColor("#CBD2D9")
LIGHT = colors.HexColor("#F5F7FA")
GREEN = colors.HexColor("#1E6B3A")

BANNER = "ENGINEERING CLARIFICATION — NOT A FABRICATION DRAWING"


def _text(value: Any) -> str:
    if value is None:
        return "NOT ESTABLISHED"
    if isinstance(value, (list, tuple)):
        return ", ".join(str(item) for item in value) if value else "NONE"
    return str(value)


def _wrap(
    c: canvas.Canvas, text: str, x: float, y: float, max_width: float,
    *, leading: float = 10.0, font: str = "Helvetica", size: float = 8.5,
    color: Any = DARK,
) -> float:
    c.setFillColor(color)
    c.setFont(font, size)
    line = ""
    for word in str(text).split():
        candidate = f"{line} {word}".strip()
        if c.stringWidth(candidate, font, size) <= max_width:
            line = candidate
        else:
            if line:
                c.drawString(x, y, line)
                y -= leading
            line = word
    if line:
        c.drawString(x, y, line)
        y -= leading
    return y


def _section(c: canvas.Canvas, x: float, y: float, title: str, width: float) -> float:
    c.setFillColor(DARK)
    c.setFont("Helvetica-Bold", 10)
    c.drawString(x, y, title.upper())
    c.setStrokeColor(RULE)
    c.setLineWidth(0.6)
    c.line(x, y - 3, x + width, y - 3)
    return y - 14


def _page_header(c: canvas.Canvas, width: float, height: float, subtitle: str) -> None:
    c.setFillColor(colors.white)
    c.rect(0, 0, width, height, fill=1, stroke=0)
    c.setFillColor(RED)
    c.rect(0, height - 34, width, 20, fill=1, stroke=0)
    c.setFillColor(colors.white)
    c.setFont("Helvetica-Bold", 9)
    c.drawCentredString(width / 2, height - 28, BANNER)
    c.setFillColor(DARK)
    c.setFont("Helvetica-Bold", 14)
    c.drawString(36, height - 58, "STEELSPEC ENGINEERING CLARIFICATION")
    c.setFillColor(MID)
    c.setFont("Helvetica", 8)
    c.drawString(36, height - 70, subtitle)


def _footer(c: canvas.Canvas, width: float, package_id: str) -> None:
    c.setFillColor(MID)
    c.setFont("Helvetica", 7)
    c.drawString(36, 24, package_id)
    c.drawRightString(width - 36, 24, "Not an engineering approval.")


def _cover(
    c: canvas.Canvas, width: float, height: float, *,
    project_id: str, package_id: str, issue_date: datetime.date,
    questions: Sequence[Any], sources: Sequence[Mapping[str, Any]],
) -> None:
    c.setFillColor(colors.white)
    c.rect(0, 0, width, height, fill=1, stroke=0)
    c.setFillColor(DARK)
    c.setFont("Helvetica-Bold", 26)
    c.drawString(48, height - 120, "ENGINEERING CLARIFICATION")
    c.drawString(48, height - 152, "PACKAGE")
    c.setFillColor(RED)
    c.setFont("Helvetica-Bold", 11)
    c.drawString(48, height - 180, BANNER)
    c.setFillColor(MID)
    c.setFont("Helvetica", 10)
    c.drawString(48, height - 208, f"Project: {project_id}")
    c.drawString(48, height - 224, f"Package: {package_id}")
    c.drawString(48, height - 240, f"Issue date: {issue_date.isoformat()}")
    counts = {"CRITICAL": 0, "HIGH": 0, "MEDIUM": 0}
    for question in questions:
        counts[question.priority] = counts.get(question.priority, 0) + 1
    c.setFont("Helvetica-Bold", 12)
    c.setFillColor(DARK)
    c.drawString(
        48, height - 286,
        f"{len(questions)} decisions: {counts.get('CRITICAL', 0)} critical, "
        f"{counts.get('HIGH', 0)} high, {counts.get('MEDIUM', 0)} medium")
    y = height - 330
    y = _section(c, 48, y, "Purpose", width - 96)
    y = _wrap(
        c,
        "This package asks the responsible structural engineer to resolve the "
        "design information that is missing from the admitted original design "
        "drawings. Each question states what the drawings establish, what "
        "remains unresolved, the affected components/connections and the "
        "original source. It does not propose engineering values and is not a "
        "fabrication drawing or an approval.",
        48, y, width - 96, size=9.5)
    y = _section(c, 48, y - 8, "How to respond", width - 96)
    for line in (
            "1. Answer every question in the enclosed response register or on "
            "the response lines.",
            "2. Cite the revised drawing, specification or signed instruction "
            "that supports each answer, including revision and SHA-256.",
            "3. Sign or approve the response. An informal or unsigned comment "
            "is not admitted and never becomes fact.",
            "4. Return the response to SteelSpec for controlled admission, "
            "re-verification and package update."):
        y = _wrap(c, line, 52, y, width - 104, size=9)
    y = _section(c, 48, y - 8, "Admitted original design sources", width - 96)
    for source in sources:
        y = _wrap(
            c,
            f"{source.get('file_name')} — SHA-256 "
            f"{source.get('actual_sha256')} — {source.get('actual_page_count')} "
            f"pages — {source.get('role')}",
            52, y, width - 104, size=8)
    c.setFillColor(MID)
    c.setFont("Helvetica", 8)
    c.drawString(
        48, 58,
        "No fabrication drawing, fabrication schedule or fabricator output was "
        "used in this package.")
    c.showPage()


def _question_block(
    c: canvas.Canvas, width: float, height: float, question: Any,
    image_path: Path | None, *, index: int,
) -> None:
    _page_header(
        c, width, height,
        f"{question.decision_id}  |  {question.priority}  |  "
        f"{question.family.replace('_', ' ').title()}")
    x = 40
    content_width = width - 80
    y = height - 96
    c.setFillColor(DARK)
    c.setFont("Helvetica-Bold", 12)
    c.drawString(x, y, f"{question.decision_id} — {question.title}")
    c.setFillColor(
        RED if question.priority == "CRITICAL"
        else colors.HexColor("#8A5A00") if question.priority == "HIGH"
        else MID)
    c.setFont("Helvetica-Bold", 8)
    c.drawRightString(
        width - 40, y, f"{question.priority}  |  STATUS {question.status}")
    y -= 18

    y = _section(c, x, y, "Engineering question", content_width)
    y = _wrap(c, question.question, x + 2, y, content_width - 4, size=9.5)

    y = _section(c, x, y - 6, "What the original drawings establish", content_width)
    if question.established_values:
        for item in question.established_values[:8]:
            y = _wrap(
                c,
                f"{item['entity_id']}.{item['field']} = "
                f"{_text(item['value'])} [admitted value]",
                x + 2, y, content_width - 4, size=8.5)
    if question.evidence:
        for evidence in question.evidence[:10]:
            if evidence.evidence_type == "PRINTED_CALLOUT":
                y = _wrap(
                    c,
                    f"Printed on {evidence.file_name} page "
                    f"{evidence.page_number} detail "
                    f"{evidence.detail_reference}: "
                    f"{evidence.callout_text}",
                    x + 2, y, content_width - 4, size=8.5, color=MID)
    if not question.established_values and not question.evidence:
        y = _wrap(
            c,
            "No explicit printed value is established for these fields.",
            x + 2, y, content_width - 4, size=8.5, color=MID)

    y = _section(c, x, y - 6, "What remains unresolved", content_width)
    y = _wrap(
        c,
        ", ".join(question.missing_information) or "NONE",
        x + 2, y, content_width - 4, size=8.5, color=RED)

    y = _section(c, x, y - 6, "Affected components and connections", content_width)
    y = _wrap(
        c,
        "Components: " + (", ".join(question.affected_components) or "NONE"),
        x + 2, y, content_width - 4, size=8.5)
    y = _wrap(
        c,
        "Connections: " + (", ".join(question.affected_connections) or "NONE"),
        x + 2, y, content_width - 4, size=8.5)
    if question.member_references:
        y = _wrap(
            c,
            "Member references: " + ", ".join(question.member_references),
            x + 2, y, content_width - 4, size=8.5)
    if question.detail_references:
        y = _wrap(
            c,
            "Detail references: " + ", ".join(question.detail_references),
            x + 2, y, content_width - 4, size=8.5)

    y = _section(c, x, y - 6, "Original design evidence", content_width)
    for reference in question.source_references[:10]:
        y = _wrap(c, reference, x + 2, y, content_width - 4, size=7.5, color=MID)
    if image_path is not None and image_path.is_file():
        try:
            image = ImageReader(str(image_path))
            iw, ih = image.getSize()
            max_w, max_h = 250, 150
            scale = min(max_w / iw, max_h / ih)
            draw_w, draw_h = iw * scale, ih * scale
            c.drawImage(
                image, x + 2, y - draw_h - 4, width=draw_w, height=draw_h,
                preserveAspectRatio=True, mask="auto")
            y -= draw_h + 10
            c.setFillColor(MID)
            c.setFont("Helvetica", 6.5)
            c.drawString(
                x + 2, y,
                "Crop of the admitted original design drawing; source and "
                "revision are cited above.")
        except Exception:
            pass

    y = _section(c, x, y - 6, "Existing conflicts", content_width)
    if question.conflicts:
        for conflict in question.conflicts[:6]:
            y = _wrap(
                c,
                f"{conflict.get('conflict_id') or 'CONFLICT'} — "
                f"{conflict.get('note') or conflict.get('status')}",
                x + 2, y, content_width - 4, size=8, color=RED)
    else:
        y = _wrap(c, "None recorded.", x + 2, y, content_width - 4, size=8)

    y = _section(c, x, y - 6, "Required response", content_width)
    y = _wrap(c, question.required_response, x + 2, y, content_width - 4, size=8.5)
    y = _wrap(
        c,
        "Please state the engineering decision and cite the revised drawing, "
        "specification or signed instruction that supports it.",
        x + 2, y, content_width - 4, size=8, color=MID)

    y = _section(c, x, y - 6, "Engineer's response", content_width)
    for label in (
            "Engineer / role / date:",
            "Decision and supporting document (revision + SHA-256):",
            "Additional clarification required (Y/N):",
            "Signature / approval:"):
        c.setFillColor(MID)
        c.setFont("Helvetica", 8)
        c.drawString(x + 2, y, label)
        c.setStrokeColor(RULE)
        c.line(x + 2, y - 12, x + content_width - 2, y - 12)
        y -= 30
    c.setFillColor(MID)
    c.setFont("Helvetica", 7)
    c.drawString(
        x, 30,
        f"{question.decision_id}  |  M39 engineer clarification  |  page "
        f"{index}")
    c.showPage()


def render_clarification_pdf(
    questions: Sequence[Any], special_issues: Sequence[Mapping[str, Any]],
    path: str | Path, *, project_id: str, package_id: str,
    issue_date: datetime.date, sources: Sequence[Mapping[str, Any]],
    images: Mapping[str, Path] | None = None,
) -> Path:
    out = Path(path)
    out.parent.mkdir(parents=True, exist_ok=True)
    width, height = A4
    c = canvas.Canvas(str(out), pagesize=A4, invariant=1)
    c.setTitle("SteelSpec engineering clarification package")
    c.setAuthor("SteelSpec")
    c.setSubject("Engineering clarification — not a fabrication drawing")
    _cover(
        c, width, height, project_id=project_id, package_id=package_id,
        issue_date=issue_date, questions=questions, sources=sources)

    # Special issues summary
    _page_header(c, width, height, "Specific issues requiring attention")
    x, y = 40, height - 96
    content_width = width - 80
    y = _section(c, x, y, "Specific issues", content_width)
    for issue in special_issues:
        y = _wrap(
            c,
            f"{issue['issue_id']} — {issue['title']} — {issue['status']} — "
            f"decisions: {', '.join(issue.get('decision_ids') or ()) or 'none'}",
            x + 2, y, content_width - 4, size=8.5,
            color=GREEN if issue["status"] == "ALREADY_VERIFIED" else DARK)
        y = _wrap(
            c, issue["statement"], x + 6, y, content_width - 10,
            size=7.5, color=MID)
    c.showPage()

    images = dict(images or {})
    sections = (
        ("A", "CRITICAL DECISIONS", "CRITICAL"),
        ("B", "HIGH-PRIORITY DECISIONS", "HIGH"),
        ("C", "MEDIUM-PRIORITY DECISIONS", "MEDIUM"),
    )
    for letter, title, priority in sections:
        items = [
            item for item in questions if item.priority == priority]
        _page_header(
            c, width, height, f"Section {letter} — {title} ({len(items)})")
        x, y = 40, height - 96
        y = _section(c, x, y, f"Section {letter}: {title}", width - 80)
        y = _wrap(
            c,
            "The following decisions are ordered by priority. Each is stated "
            "with its original design evidence and the exact unresolved "
            "information.",
            x, y, width - 80, size=9)
        c.showPage()
        for item in items:
            image = images.get(item.decision_id)
            _question_block(c, width, height, item, image, index=0)

    # Response summary checklist
    _page_header(c, width, height, "Response summary checklist")
    x, y = 40, height - 96
    y = _section(c, x, y, "Decision checklist", width - 80)
    for item in questions:
        if y < 60:
            c.showPage()
            _page_header(c, width, height, "Response summary checklist")
            x, y = 40, height - 96
            y = _section(c, x, y, "Decision checklist (continued)", width - 80)
        c.setFillColor(MID)
        c.setFont("Helvetica", 7.5)
        c.drawString(
            x, y,
            f"[ ] {item.decision_id}  {item.priority:<8}  {item.family:<22}  "
            f"{item.title[:55]}")
        y -= 10.5
    c.showPage()
    c.save()
    return out


def write_clarification_markdown(
    questions: Sequence[Any], special_issues: Sequence[Mapping[str, Any]],
    path: str | Path, *, project_id: str, package_id: str,
    issue_date: datetime.date, sources: Sequence[Mapping[str, Any]],
) -> Path:
    out = Path(path)
    out.parent.mkdir(parents=True, exist_ok=True)
    lines: list[str] = [
        "# SteelSpec Engineering Clarification Package",
        "",
        f"**Project:** {project_id}  ",
        f"**Package:** {package_id}  ",
        f"**Issue date:** {issue_date.isoformat()}  ",
        "",
        f"**{BANNER}**",
        "",
        "This package asks the responsible structural engineer to resolve design "
        "information missing from the admitted original design drawings. It "
        "does not propose engineering values, does not replace approved design "
        "documentation, and is not a fabrication drawing or an approval.",
        "",
        "## How to respond",
        "",
        "1. Answer every decision in the response register.",
        "2. Cite the revised drawing, specification or signed instruction that "
        "supports each answer, including revision and SHA-256.",
        "3. Sign or approve the response. An informal or unsigned comment is "
        "not admitted and never becomes fact.",
        "4. Return the response for controlled admission and re-verification.",
        "",
        "## Admitted original design sources",
        "",
        "| File | SHA-256 | Pages | Role |",
        "|---|---|---:|---|",
    ]
    for source in sources:
        lines.append(
            f"| {source.get('file_name')} | `{source.get('actual_sha256')}` | "
            f"{source.get('actual_page_count')} | {source.get('role')} |")
    lines.extend(["", "## Specific issues requiring attention", ""])
    for issue in special_issues:
        lines.append(
            f"- **{issue['issue_id']} — {issue['title']}** "
            f"({issue['status']}). Decisions: "
            f"{', '.join(issue.get('decision_ids') or ()) or 'none'}. "
            f"{issue['statement']}")
    for letter, title, priority in (
            ("A", "Critical decisions", "CRITICAL"),
            ("B", "High-priority decisions", "HIGH"),
            ("C", "Medium-priority decisions", "MEDIUM")):
        items = [item for item in questions if item.priority == priority]
        lines.extend([
            "",
            f"## Section {letter} — {title} ({len(items)})",
            "",
        ])
        for item in items:
            lines.extend([
                f"### {item.decision_id} — {item.title}",
                "",
                f"**Priority:** {item.priority}  ",
                f"**Family:** {item.family}  ",
                f"**Status:** {item.status}",
                "",
                f"**Engineering question:** {item.question}",
                "",
                "**What the original drawings establish:**",
                "",
            ])
            if item.established_values:
                for value in item.established_values:
                    lines.append(
                        f"- `{value['entity_id']}.{value['field']}` = "
                        f"`{_text(value['value'])}` [admitted value]")
            for evidence in item.evidence[:10]:
                if evidence.evidence_type == "PRINTED_CALLOUT":
                    lines.append(
                        f"- Printed on {evidence.file_name} page "
                        f"{evidence.page_number} detail "
                        f"{evidence.detail_reference}: "
                        f"“{evidence.callout_text}”")
            if not item.established_values and not item.evidence:
                lines.append("- No explicit printed value is established.")
            lines.extend([
                "",
                "**What remains unresolved:** "
                + (", ".join(item.missing_information) or "NONE"),
                "",
                "**Affected components:** "
                + (", ".join(item.affected_components) or "NONE"),
                "",
                "**Affected connections:** "
                + (", ".join(item.affected_connections) or "NONE"),
                "",
                "**Original design evidence:**",
                "",
            ])
            for reference in item.source_references[:10]:
                lines.append(f"- {reference}")
            lines.extend([
                "",
                "**Existing conflicts:** "
                + (", ".join(
                    str(conflict.get("conflict_id") or "CONFLICT")
                    for conflict in item.conflicts) or "None recorded."),
                "",
                f"**Required response:** {item.required_response}",
                "",
                "**Engineer response:**",
                "",
                "| Field | Response |",
                "|---|---|",
                "| Engineer / role / date | |",
                "| Decision and supporting document (revision + SHA-256) | |",
                "| Additional clarification required (Y/N) | |",
                "| Signature / approval | |",
                "",
            ])
    out.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return out
