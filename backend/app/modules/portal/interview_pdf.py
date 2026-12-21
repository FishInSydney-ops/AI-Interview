"""Generate downloadable Chinese A4 PDF interview reports using PyMuPDF."""

import html
import io
from datetime import datetime, timedelta, timezone

import pymupdf

SHANGHAI_TZ = timezone(timedelta(hours=8))

DIFFICULTY_TEXT = {
    "easy": "简单（基础面试）",
    "medium": "中等（进阶面试）",
    "hard": "困难（高级面试）",
}

PDF_CSS = """
body {
  font-family: china-ss, sans-serif;
  font-size: 9.5pt;
  line-height: 1.55;
  color: #1f2937;
}
h1 {
  font-size: 18pt;
  color: #2f2a72;
  margin: 0 0 4pt 0;
}
h2 {
  font-size: 12pt;
  color: #2f2a72;
  border-bottom: 1.5pt solid #d9d6f5;
  padding-bottom: 3pt;
  margin: 14pt 0 8pt 0;
}
h3 {
  font-size: 10pt;
  color: #1e293b;
  margin: 0 0 4pt 0;
}
p { margin: 0 0 5pt 0; }
.meta {
  font-size: 9pt;
  color: #64748b;
  margin-bottom: 10pt;
}
.hero {
  background-color: #f4f2ff;
  border: 1pt solid #d9d6f5;
  padding: 10pt 12pt;
  margin-bottom: 10pt;
}
table {
  width: 100%;
  border-collapse: collapse;
  margin-bottom: 8pt;
}
th, td {
  border: 0.6pt solid #dbe1ee;
  padding: 5pt 7pt;
  text-align: left;
  vertical-align: top;
}
th {
  background-color: #f3f5fa;
  color: #334155;
  font-weight: bold;
}
.score-big {
  font-size: 20pt;
  font-weight: bold;
  color: #5b4ce0;
}
.ok { color: #15803d; font-weight: bold; }
.warn { color: #b45309; font-weight: bold; }
.bad { color: #b91c1c; font-weight: bold; }
.box-good {
  background-color: #f2fbf5;
  border: 0.8pt solid #bbf7d0;
  padding: 7pt 9pt;
  margin-bottom: 7pt;
}
.box-weak {
  background-color: #fff6f6;
  border: 0.8pt solid #fecaca;
  padding: 7pt 9pt;
  margin-bottom: 7pt;
}
.box-tip {
  background-color: #f0f7ff;
  border: 0.8pt solid #bfdbfe;
  padding: 7pt 9pt;
  margin-bottom: 7pt;
}
.qa-card {
  border: 0.8pt solid #d8deec;
  padding: 8pt 10pt;
  margin-bottom: 10pt;
  background-color: #ffffff;
}
.qa-head {
  background-color: #f5f6fc;
  padding: 4pt 7pt;
  margin-bottom: 6pt;
  font-weight: bold;
  color: #2f2a72;
}
.qa-label {
  font-weight: bold;
  color: #4338ca;
}
.qa-user {
  font-weight: bold;
  color: #0369a1;
}
.qa-ref {
  background-color: #f8fafc;
  border-left: 2pt solid #94a3b8;
  padding: 5pt 7pt;
  margin-top: 5pt;
  color: #475569;
  font-size: 8.8pt;
}
.muted {
  color: #64748b;
  font-size: 8.6pt;
}
ul, ol {
  margin: 2pt 0 4pt 14pt;
  padding: 0;
}
li { margin-bottom: 2.5pt; }
"""


def _esc(value: object) -> str:
    text = "" if value is None else str(value)
    return html.escape(text, quote=True).replace("\r\n", "\n").replace("\n", "<br/>")


def _fmt_time(value: object) -> str:
    if isinstance(value, datetime):
        dt = value if value.tzinfo else value.replace(tzinfo=timezone.utc)
        return dt.astimezone(SHANGHAI_TZ).strftime("%Y-%m-%d %H:%M")
    return _esc(value)


def _fmt_duration(seconds: int) -> str:
    mins, secs = divmod(max(0, int(seconds)), 60)
    if mins == 0:
        return f"{secs} 秒"
    return f"{mins} 分 {secs:02d} 秒"


def _score_class(score_10: int) -> str:
    if score_10 >= 8:
        return "ok"
    if score_10 >= 6:
        return "warn"
    return "bad"


def _build_report_html(
    *,
    session: dict,
    trend: dict | None,
    report: dict,
    items: list[dict],
    messages: list[dict],
) -> str:
    subject_name = _esc(session.get("subject_name_snapshot") or "AI 面试")
    diff_text = _esc(DIFFICULTY_TEXT.get(session.get("difficulty", ""), session.get("difficulty")))
    started = _fmt_time(session.get("started_at"))
    duration = _fmt_duration(session.get("elapsed_seconds") or 0)
    total_score = int(session.get("total_score") or 0)
    accuracy = int(session.get("accuracy_rate") or 0)
    answered_count = int(session.get("answered_count") or 0)
    question_count = int(session.get("question_count") or answered_count)

    trend_html = ""
    if trend:
        delta = int(trend.get("delta") or 0)
        if delta > 0:
            trend_html = f'<span class="ok">相比上次提升 +{delta} 分</span>'
        elif delta < 0:
            trend_html = f'<span class="bad">相比上次下降 {delta} 分</span>'
        else:
            trend_html = '<span class="warn">与上次持平</span>'
        trend_html += f"（上次得分 {int(trend.get('previous_score') or 0)} 分）"
    else:
        trend_html = '<span class="muted">本方向暂无可对比历史记录</span>'

    summary = _esc(report.get("summary") or "")
    dimensions = report.get("dimensions") or []
    strengths = report.get("strengths") or []
    weaknesses = report.get("weaknesses") or []
    suggestions = report.get("suggestions") or []
    cards = report.get("improvement_cards") or {}

    dim_rows = []
    for idx in range(0, len(dimensions), 2):
        left = dimensions[idx]
        right = dimensions[idx + 1] if idx + 1 < len(dimensions) else None
        left_cell = (
            f"<td>{_esc(left.get('name'))}</td>"
            f"<td><strong>{int(left.get('score') or 0)}</strong> 分</td>"
        )
        right_cell = (
            f"<td>{_esc(right.get('name'))}</td>"
            f"<td><strong>{int(right.get('score') or 0)}</strong> 分</td>"
            if right
            else "<td></td><td></td>"
        )
        dim_rows.append(f"<tr>{left_cell}{right_cell}</tr>")

    strengths_html = "".join(f"<li>{_esc(s)}</li>" for s in strengths)
    weak_html = "".join(
        f"<li><strong>{_esc(w.get('issue'))}</strong><br/>"
        f"<span class='muted'>建议：{_esc(w.get('advice'))}</span></li>"
        for w in weaknesses
    )
    suggestion_html = "".join(f"<li>{_esc(s)}</li>" for s in suggestions)

    # Extract optional intro messages
    intro_blocks = []
    intro_prompt = next((m for m in messages if m.get("message_type") == "intro_prompt"), None)
    intro_answer = next((m for m in messages if m.get("message_type") == "intro_answer"), None)
    if intro_prompt and intro_answer:
        intro_blocks.append(
            "<div class='qa-card'>"
            "<div class='qa-head'>开场环节 · 自我介绍（不计分）</div>"
            f"<p><span class='qa-label'>面试官：</span>{_esc(intro_prompt.get('content'))}</p>"
            f"<p><span class='qa-user'>候选人：</span>{_esc(intro_answer.get('content'))}</p>"
            "</div>"
        )

    qa_blocks = []
    for item in items:
        if item.get("status") == "pending":
            continue
        order = item.get("question_order")
        topic = _esc(item.get("topic_snapshot") or "综合")
        diff_item = _esc(
            DIFFICULTY_TEXT.get(
                item.get("difficulty_snapshot", ""), item.get("difficulty_snapshot")
            )
        )
        score = item.get("ai_score")
        if score is not None:
            score_html = f'<span class="{_score_class(int(score))}">得分：{int(score)} / 10</span>'
        else:
            score_html = '<span class="muted">未作答 / 已跳过</span>'

        parts = [
            "<div class='qa-card'>",
            f"<div class='qa-head'>第 {order} 题 · {topic} · {diff_item} ｜ {score_html}</div>",
            f"<p><span class='qa-label'>面试官提问：</span>{_esc(item.get('prompt_snapshot'))}</p>",
        ]
        if item.get("initial_answer"):
            parts.append(
                f"<p><span class='qa-user'>学员初答：</span>{_esc(item.get('initial_answer'))}</p>"
            )
        raw_followups = item.get("followups_json")
        followups = []
        if isinstance(raw_followups, list) and raw_followups:
            followups = [f for f in raw_followups if isinstance(f, dict) and f.get("question")]
        elif item.get("followup_question"):
            followups = [
                {
                    "question": item.get("followup_question"),
                    "answer": item.get("followup_answer"),
                }
            ]
        for idx, fu in enumerate(followups, start=1):
            parts.append(
                f"<p><span class='qa-label'>追问（第 {idx} 轮）：</span>"
                f"{_esc(fu.get('question'))}</p>"
            )
            if fu.get("answer"):
                parts.append(
                    f"<p><span class='qa-user'>学员追答（第 {idx} 轮）：</span>"
                    f"{_esc(fu.get('answer'))}</p>"
                )
        if item.get("ai_feedback"):
            parts.append(
                f"<p><span class='qa-label'>AI 点评：</span>{_esc(item.get('ai_feedback'))}</p>"
            )
        key_points = item.get("ai_key_points") or []
        if key_points:
            kp_text = "、".join(_esc(k) for k in key_points)
            parts.append(f"<p class='muted'>关键要点：{kp_text}</p>")
        if item.get("reference_answer_snapshot"):
            parts.append(
                f"<div class='qa-ref'><strong>参考要点：</strong>"
                f"{_esc(item.get('reference_answer_snapshot'))}</div>"
            )
        parts.append("</div>")
        qa_blocks.append("".join(parts))

    closing_msg = next((m for m in reversed(messages) if m.get("message_type") == "closing"), None)
    closing_html = (
        "<div class='box-tip'><strong>面试官结语：</strong>"
        f"{_esc(closing_msg.get('content'))}</div>"
        if closing_msg
        else ""
    )

    return f"""
    <html>
      <body>
        <h1>云枢智学 · AI 面试评估报告</h1>
        <p class="meta">
          技术方向：{subject_name} ｜ 难度：{diff_text} ｜ 时间：{started}（北京时间）
        </p>

        <div class="hero">
          <table>
            <tr>
              <td style="width:28%; border:none;">
                <div class="muted">综合评分</div>
                <div class="score-big">
                  {total_score} <span style="font-size:11pt;color:#64748b;">/ 100</span>
                </div>
              </td>
              <td style="width:24%; border:none;">
                <div class="muted">达标率（≥6分）</div>
                <div><strong>{accuracy}%</strong></div>
              </td>
              <td style="width:24%; border:none;">
                <div class="muted">答题数量</div>
                <div><strong>{answered_count} / {question_count} 题</strong></div>
              </td>
              <td style="width:24%; border:none;">
                <div class="muted">面试时长</div>
                <div><strong>{duration}</strong></div>
              </td>
            </tr>
          </table>
          <p><strong>历史趋势：</strong>{trend_html}</p>
          <p><strong>综合评价：</strong>{summary}</p>
        </div>

        <h2>一、能力维度分析</h2>
        <table>
          <thead>
            <tr>
              <th style="width:30%;">维度</th>
              <th style="width:20%;">得分</th>
              <th style="width:30%;">维度</th>
              <th style="width:20%;">得分</th>
            </tr>
          </thead>
          <tbody>
            {"".join(dim_rows)}
          </tbody>
        </table>

        <h2>二、优缺点分析</h2>
        <div class="box-good">
          <h3>优点亮点</h3>
          <ul>{strengths_html}</ul>
        </div>
        <div class="box-weak">
          <h3>待提升项</h3>
          <ul>{weak_html}</ul>
        </div>

        <h2>三、改进建议与后续方向</h2>
        <div class="box-tip">
          <h3>改进建议</h3>
          <ol>{suggestion_html}</ol>
        </div>
        <table>
          <tr>
            <th style="width:33%;">推荐刷题</th>
            <th style="width:33%;">推荐课程</th>
            <th style="width:34%;">推荐复练</th>
          </tr>
          <tr>
            <td>{_esc(cards.get("questions"))}</td>
            <td>{_esc(cards.get("courses"))}</td>
            <td>{_esc(cards.get("retry"))}</td>
          </tr>
        </table>

        <h2>四、完整面试对话记录</h2>
        {"".join(intro_blocks)}
        {"".join(qa_blocks)}
        {closing_html}
        <p class="muted" style="margin-top:12pt;">
          本报告由云枢智学 AI 面试官基于实际作答自动生成，仅供学习复盘参考。
        </p>
      </body>
    </html>
    """


def build_interview_report_pdf(
    *,
    session: dict,
    trend: dict | None,
    report: dict,
    items: list[dict],
    messages: list[dict],
) -> bytes:
    html_content = _build_report_html(
        session=session,
        trend=trend,
        report=report,
        items=items,
        messages=messages,
    )
    buf = io.BytesIO()
    story = pymupdf.Story(html_content, user_css=PDF_CSS)
    mediabox = pymupdf.paper_rect("a4")
    content_rect = mediabox + (38, 38, -38, -42)
    writer = pymupdf.DocumentWriter(buf)
    more = 1
    while more:
        device = writer.begin_page(mediabox)
        more, _ = story.place(content_rect)
        story.draw(device)
        writer.end_page()
    writer.close()

    doc = pymupdf.open(stream=buf.getvalue(), filetype="pdf")
    try:
        doc.subset_fonts()
        return doc.tobytes(garbage=4, deflate=True)
    finally:
        doc.close()
