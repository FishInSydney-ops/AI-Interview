"""Unit tests for dynamic selection, multi-round follow-ups, unified batch grading, and PDF."""

import json
from datetime import datetime, timezone
from types import SimpleNamespace

import pymupdf
import pytest

from app.common.errors import AppError
from app.modules.portal.interview_llm import (
    InterviewAgent,
    build_fallback_report,
    parse_batch_grades_payload,
    parse_next_step_payload,
    parse_report_payload,
    parse_selection_payload,
)
from app.modules.portal.interview_pdf import build_interview_report_pdf


class FakeHttp:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []

    def request(self, method, url, body=None, headers=None, timeout=None):
        self.calls.append(
            {
                "method": method,
                "url": url,
                "body": json.loads(body.decode("utf-8")) if body else None,
                "headers": headers or {},
            }
        )
        status, payload = self.responses.pop(0)
        data = payload if isinstance(payload, bytes) else json.dumps(payload).encode("utf-8")
        return SimpleNamespace(status=status, data=data)


def test_parse_selection_payload():
    picked = parse_selection_payload(
        '{"question_id": 22, "reply": "很高兴认识你，下面开始第一题。"}',
        valid_ids=[11, 22, 33],
    )
    assert picked == {"question_id": 22, "reply": "很高兴认识你，下面开始第一题。"}

    fallback = parse_selection_payload(
        '{"question_id": 999, "reply": ""}',
        valid_ids=[11, 22],
    )
    assert fallback["question_id"] == 11
    assert fallback["reply"]


def test_parse_next_step_payload_followups_and_next():
    fu = parse_next_step_payload(
        '{"action": "followup", "comment": "不错", "followup_question": "锁续期怎么处理？"}',
        allow_followup=True,
        valid_next_ids=[5, 6],
    )
    assert fu["action"] == "followup"
    assert fu["followup_question"] == "锁续期怎么处理？"

    with pytest.raises(ValueError):
        parse_next_step_payload(
            '{"action": "followup", "comment": "超限", "followup_question": "第3轮"}',
            allow_followup=False,
            valid_next_ids=[5, 6],
        )

    nxt = parse_next_step_payload(
        '{"action": "next", "comment": "记录好了，继续下一题", "next_question_id": 6}',
        allow_followup=False,
        valid_next_ids=[5, 6],
    )
    assert nxt["action"] == "next"
    assert nxt["next_question_id"] == 6

    last = parse_next_step_payload(
        '{"action": "next", "comment": "全部完成", "next_question_id": null}',
        allow_followup=False,
        valid_next_ids=[],
    )
    assert last["action"] == "next"
    assert last["next_question_id"] is None


def test_parse_batch_grades_payload():
    raw = json.dumps(
        {
            "results": [
                {
                    "question_order": 2,
                    "score": 8.6,
                    "feedback": "回答全面",
                    "key_points": ["要点A", "要点A"],
                },
                {
                    "question_order": 1,
                    "score": 7,
                    "feedback": "追答补齐了要点",
                    "key_points": ["原理"],
                },
            ]
        }
    )
    parsed = parse_batch_grades_payload(raw, expected_orders=[1, 2])
    assert [r["question_order"] for r in parsed] == [1, 2]
    assert parsed[0]["score"] == 7
    assert parsed[1]["score"] == 9
    assert parsed[1]["key_points"] == ["要点A"]

    with pytest.raises(ValueError):
        parse_batch_grades_payload(raw, expected_orders=[1, 2, 3])


def test_parse_report_payload_normalizes_six_dimensions():
    raw = json.dumps(
        {
            "summary": "整体表现不错",
            "dimensions": [{"name": "基础", "score": 88}, {"name": "工程化", "score": 120}],
            "strengths": ["逻辑清晰"],
            "weaknesses": [{"issue": "深度略浅", "advice": "多复盘源码"}],
            "suggestions": ["加强项目总结"],
            "improvement_cards": {"questions": "多刷题", "courses": "看课程", "retry": "再来一次"},
        }
    )
    report = parse_report_payload(raw, total_score=75)
    assert len(report["dimensions"]) == 6
    assert report["dimensions"][0] == {"name": "基础", "score": 88}
    assert report["dimensions"][1] == {"name": "工程化", "score": 100}
    assert report["dimensions"][2]["score"] == 75


def test_agent_unconfigured_and_retry_without_response_format():
    unconfigured = InterviewAgent(base_url="", api_key="", model="")
    with pytest.raises(AppError) as exc:
        unconfigured.select_first_question(
            subject_name="AI",
            difficulty="medium",
            student_intro="hi",
            candidates=[{"id": 1, "prompt": "q1", "difficulty": "medium", "topic": "t"}],
        )
    assert exc.value.code == "AI_NOT_CONFIGURED"

    http = FakeHttp(
        [
            (400, {"error": {"message": "response_format not supported"}}),
            (
                200,
                {
                    "choices": [
                        {
                            "message": {
                                "content": json.dumps(
                                    {"question_id": 2, "reply": "欢迎，我们开始第一题。"}
                                )
                            }
                        }
                    ]
                },
            ),
        ]
    )
    agent = InterviewAgent("https://example.com/v1/", "sk-test", "mock-model", http_client=http)
    res = agent.select_first_question(
        subject_name="AI",
        difficulty="medium",
        student_intro="熟悉 RAG",
        candidates=[
            {"id": 1, "prompt": "q1", "difficulty": "medium", "topic": "t1"},
            {"id": 2, "prompt": "q2", "difficulty": "medium", "topic": "RAG"},
        ],
    )
    assert res["question_id"] == 2
    assert len(http.calls) == 2
    assert "response_format" in http.calls[0]["body"]
    assert "response_format" not in http.calls[1]["body"]


def test_build_interview_report_pdf_with_two_followups_and_escaping():
    session = {
        "id": 42,
        "subject_name_snapshot": "AI应用与智能体开发",
        "difficulty": "medium",
        "started_at": datetime(2026, 12, 20, 6, 30, tzinfo=timezone.utc),
        "elapsed_seconds": 325,
        "total_score": 84,
        "accuracy_rate": 100,
        "answered_count": 1,
        "question_count": 1,
    }
    items = [
        {
            "question_order": 1,
            "topic_snapshot": "RAG检索增强",
            "difficulty_snapshot": "medium",
            "status": "answered",
            "prompt_snapshot": "请解释 RAG 的核心流程与 <script>alert(1)</script> 防护。",
            "reference_answer_snapshot": "分块、向量化、召回重排与生成。",
            "initial_answer": "先检索文档片段再拼接提示词。",
            "followups_json": [
                {"question": "如何缓解召回噪声？", "answer": "增加 Rerank 重排。"},
                {"question": "相似度阈值怎么定？", "answer": "用离线评测集做召回精确权衡。"},
            ],
            "ai_score": 8,
            "ai_feedback": "回答准确，两轮追答补充了关键优化点。",
            "ai_key_points": ["向量检索", "Rerank"],
        }
    ]
    messages = [
        {"role": "ai", "message_type": "intro_prompt", "content": "请先介绍自己。"},
        {"role": "user", "message_type": "intro_answer", "content": "我有两年 AI 应用开发经验。"},
        {"role": "ai", "message_type": "closing", "content": "感谢参与，再见。"},
    ]
    report = build_fallback_report(
        subject_name="AI应用与智能体开发",
        difficulty="medium",
        total_score=84,
        accuracy_rate=100,
        items=items,
    )
    pdf_bytes = build_interview_report_pdf(
        session=session,
        trend={"previous_score": 76, "delta": 8},
        report=report,
        items=items,
        messages=messages,
    )
    assert pdf_bytes.startswith(b"%PDF-")
    assert len(pdf_bytes) < 500_000

    doc = pymupdf.open(stream=pdf_bytes, filetype="pdf")
    try:
        full_text = "\n".join(page.get_text() for page in doc)
    finally:
        doc.close()

    assert "AI 面试评估报告" in full_text
    assert "追问（第 1 轮）" in full_text
    assert "追问（第 2 轮）" in full_text
    assert "相似度阈值怎么定" in full_text
    assert "提升 +8 分" in full_text
    assert "<script>alert(1)</script>" in full_text
