"""Unit tests for objective grading, presentation tokens, and OpenAI-compatible LLM grader."""

import json
import time
from types import SimpleNamespace

import pytest

from app.common.errors import AppError
from app.modules.portal.llm import ShortAnswerGrader, parse_grading_payload
from app.modules.portal.practice_service import PresentationSigner, grade_objective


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


def test_parse_grading_payload_variants():
    plain = parse_grading_payload(
        '{"score": 8, "feedback": "回答准确", "key_points": ["要点A", "要点A", "要点B"]}'
    )
    assert plain == {
        "score": 8,
        "is_correct": True,
        "feedback": "回答准确",
        "key_points": ["要点A", "要点B"],
    }
    fenced = parse_grading_payload(
        '评分如下：\n```json\n{"score": 5.4, "feedback": "缺少核心要点", '
        '"key_points": ["原理"]}\n```'
    )
    assert fenced["score"] == 5 and fenced["is_correct"] is False
    boundary = parse_grading_payload('{"score": 6, "feedback": "基本正确"}')
    assert boundary["score"] == 6 and boundary["is_correct"] is True
    clamped = parse_grading_payload('{"score": 99, "feedback": "非常好"}')
    assert clamped["score"] == 10 and clamped["is_correct"] is True
    with pytest.raises(ValueError):
        parse_grading_payload('{"score": true, "feedback": "异常"}')
    with pytest.raises(ValueError):
        parse_grading_payload("没有 JSON 的文本")


def test_grader_unconfigured_and_errors():
    grader = ShortAnswerGrader(base_url="", api_key="", model="")
    with pytest.raises(AppError) as exc:
        grader.grade(prompt="q", reference_answer="ref", submitted_answer="ans")
    assert exc.value.status == 503 and exc.value.code == "AI_NOT_CONFIGURED"

    bad_http = FakeHttp([(500, {"error": "boom"})])
    configured = ShortAnswerGrader(
        "https://example.com/v1", "sk-test", "gpt-test", http_client=bad_http
    )
    with pytest.raises(AppError) as exc2:
        configured.grade(prompt="q", reference_answer="ref", submitted_answer="ans")
    assert exc2.value.status == 503 and exc2.value.code == "SERVICE_UNAVAILABLE"

    bad_json_http = FakeHttp([(200, {"choices": [{"message": {"content": "not json"}}]})])
    bad_json = ShortAnswerGrader(
        "https://example.com/v1", "sk-test", "gpt-test", http_client=bad_json_http
    )
    with pytest.raises(AppError) as exc3:
        bad_json.grade(prompt="q", reference_answer="ref", submitted_answer="ans")
    assert exc3.value.status == 503 and exc3.value.code == "SERVICE_UNAVAILABLE"


def test_grader_success_and_fallback_without_response_format():
    http = FakeHttp(
        [
            (400, {"error": {"message": "response_format json_object is not supported"}}),
            (
                200,
                {
                    "choices": [
                        {
                            "message": {
                                "content": json.dumps(
                                    {
                                        "score": 7,
                                        "feedback": "核心概念正确",
                                        "key_points": ["上下文管理"],
                                    }
                                )
                            }
                        }
                    ]
                },
            ),
        ]
    )
    grader = ShortAnswerGrader("https://example.com/v1/", "", "local-model", http_client=http)
    result = grader.grade(
        prompt="什么是 RAG?", reference_answer="检索增强生成", submitted_answer="先检索再生成"
    )
    assert result["score"] == 7 and result["is_correct"] is True
    assert len(http.calls) == 2
    assert http.calls[0]["url"] == "https://example.com/v1/chat/completions"
    assert "response_format" in http.calls[0]["body"]
    assert "response_format" not in http.calls[1]["body"]
    assert "Authorization" not in http.calls[0]["headers"]


def test_grade_objective_rules():
    single_opts = [
        {"option_order": 1, "content": "A", "is_correct": False},
        {"option_order": 2, "content": "B", "is_correct": True},
    ]
    assert grade_objective("single", single_opts, [2]) == (True, {2})
    assert grade_objective("single", single_opts, [1]) == (False, {1})
    assert grade_objective("judgment", single_opts, [2]) == (True, {2})
    with pytest.raises(AppError):
        grade_objective("single", single_opts, [1, 2])
    with pytest.raises(AppError):
        grade_objective("single", single_opts, [3])

    multi_opts = [
        {"option_order": 1, "content": "A", "is_correct": True},
        {"option_order": 2, "content": "B", "is_correct": True},
        {"option_order": 3, "content": "C", "is_correct": False},
    ]
    assert grade_objective("multiple", multi_opts, [2, 1]) == (True, {1, 2})
    assert grade_objective("multiple", multi_opts, [1]) == (False, {1})
    with pytest.raises(AppError):
        grade_objective("multiple", multi_opts, [1, 1])
    with pytest.raises(AppError):
        grade_objective("multiple", multi_opts, [])


def test_presentation_signer():
    signer = PresentationSigner(b"secret-key", ttl_seconds=60)
    token = signer.issue(student_id=1, session_id=2, question_id=3, revision=4)
    assert signer.verify(token, student_id=1, session_id=2, question_id=3) == 4
    with pytest.raises(AppError):
        signer.verify(token, student_id=9, session_id=2, question_id=3)
    with pytest.raises(AppError):
        signer.verify(token + "x", student_id=1, session_id=2, question_id=3)

    expired = PresentationSigner(b"secret-key", ttl_seconds=-5).issue(
        student_id=1, session_id=2, question_id=3, revision=4
    )
    time.sleep(0.01)
    with pytest.raises(AppError) as exc:
        signer.verify(expired, student_id=1, session_id=2, question_id=3)
    assert exc.value.code == "QUESTION_CHANGED"
