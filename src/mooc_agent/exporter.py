"""Export questions and answers to JSON, Markdown, CSV, and MuJin AnswererWrapper config."""

from __future__ import annotations

import csv
import io
import json
from typing import Any

from .models import QuestionWithAnswer


def export_json(items: list[QuestionWithAnswer]) -> str:
    payload = [
        {
            "question": item.question.model_dump(exclude={"raw_html"}),
            "answer": item.answer.model_dump() if item.answer else None,
        }
        for item in items
    ]
    return json.dumps(payload, ensure_ascii=False, indent=2)


def export_markdown(items: list[QuestionWithAnswer]) -> str:
    lines = ["# 课程练习题库与解析导出", ""]
    for idx, qa in enumerate(items, start=1):
        q = qa.question
        a = qa.answer
        lines.append(f"## {idx}. [{q.question_type.value}] {q.stem}")
        lines.append("")
        if q.options:
            for opt in q.options:
                lines.append(f"- **{opt.label}.** {opt.text}")
            lines.append("")
        if q.formulas:
            lines.append("**公式:** " + ", ".join(f"`{f.latex}`" for f in q.formulas))
            lines.append("")
        if q.images:
            lines.append("**图片:** " + ", ".join(img.local_path or img.src for img in q.images))
            lines.append("")
        if a:
            lines.append(f"- **推荐答案:** `{a.answer_text}`")
            if a.answer_labels:
                lines.append(f"- **参考选项:** {', '.join(a.answer_labels)}")
            lines.append(f"- **置信度 / 审核状态:** {a.confidence:.2f} / `{a.review_status.value}`")
            if a.explanation:
                lines.append(f"- **解析:** {a.explanation}")
            if a.evidence:
                lines.append(f"- **依据:** {'; '.join(a.evidence)}")
        else:
            lines.append("- **推荐答案:** *(尚未求解)*")
        lines.append("")
        lines.append("---")
        lines.append("")
    return "\n".join(lines)


def export_csv(items: list[QuestionWithAnswer]) -> str:
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(
        [
            "id",
            "type",
            "stem",
            "options",
            "answer_text",
            "answer_labels",
            "confidence",
            "review_status",
            "explanation",
            "evidence",
            "course_name",
        ]
    )
    for qa in items:
        q = qa.question
        a = qa.answer
        opts = " | ".join(f"{o.label}. {o.text}" for o in q.options)
        writer.writerow(
            [
                q.id,
                q.question_type.value,
                q.stem,
                opts,
                a.answer_text if a else "",
                ",".join(a.answer_labels) if a else "",
                f"{a.confidence:.2f}" if a else "",
                a.review_status.value if a else "unsolved",
                a.explanation if a else "",
                "; ".join(a.evidence) if a else "",
                q.source.course_name,
            ]
        )
    return buf.getvalue()


def generate_mujin_config(host: str = "127.0.0.1", port: int = 8765) -> list[dict[str, Any]]:
    """
    Generate the official AnswererWrapper JSON config compatible with MuJin / OCSJS.
    Multi-select answers are already joined with '#' by the local server.
    """
    base_url = f"http://{host}:{port}"
    return [
        {
            "name": "本地通信工程AI题库 (MOOC Agent)",
            "homepage": base_url,
            "url": f"{base_url}/api/mujin/search",
            "method": "post",
            "type": "GM_xmlhttpRequest",
            "contentType": "json",
            "headers": {"Content-Type": "application/json"},
            "data": {
                "title": "${title}",
                "options": "${options}",
                "type": "${type}",
            },
            "handler": "return (res) => res && res.code === 1 && res.answer ? [res.question, res.answer] : undefined",
        }
    ]
