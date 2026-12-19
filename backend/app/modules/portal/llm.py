"""OpenAI-compatible LLM grader for short-answer practice questions."""

import json
import logging
import re

from urllib3 import PoolManager
from urllib3.util import Retry, Timeout

from app.common.errors import AppError

logger = logging.getLogger("yunshu.llm")

PASS_SCORE = 6
MAX_FEEDBACK_LENGTH = 2000
MAX_KEY_POINTS = 8
MAX_KEY_POINT_LENGTH = 80

SYSTEM_PROMPT = (
    "你是云枢智学平台的技术面试与刷题阅卷助手。"
    "请严格结合题目、参考答案和解析（如有），对学员的简答作答进行客观、公正、简洁的评分。\n"
    "评分标准（0–10 的整数分）：\n"
    "- 9–10 分：核心要点完整、表述准确清晰，与参考答案高度一致。\n"
    "- 6–8 分：命中主要核心要点，基本正确，允许表述方式不同或略有遗漏（6 分及以上为通过）。\n"
    "- 3–5 分：仅答出部分次要概念，关键要点缺失或存在明显偏差。\n"
    "- 0–2 分：未答到核心、明显错误、答非所问或敷衍作答。\n"
    "只输出严格合法的 JSON 对象，不要包含额外文字，格式为：\n"
    '{"score": 0到10的整数, "feedback": "简洁具体的中文评语（指出答对和缺失之处）", '
    '"key_points": ["核心要点1", "核心要点2"]}'
)


def extract_json_object(raw_text: str) -> dict:
    text = raw_text.strip()
    if not text:
        raise ValueError("empty response")
    try:
        parsed = json.loads(text)
        if isinstance(parsed, dict):
            return parsed
    except json.JSONDecodeError:
        pass
    fenced = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", text, flags=re.DOTALL | re.IGNORECASE)
    if fenced:
        parsed = json.loads(fenced.group(1))
        if isinstance(parsed, dict):
            return parsed
    start = text.find("{")
    end = text.rfind("}")
    if 0 <= start < end:
        parsed = json.loads(text[start : end + 1])
        if isinstance(parsed, dict):
            return parsed
    raise ValueError("no JSON object found")


def parse_grading_payload(raw_text: str) -> dict:
    data = extract_json_object(raw_text)
    raw_score = data.get("score")
    if isinstance(raw_score, bool) or not isinstance(raw_score, (int, float)):
        raise ValueError("invalid score")
    score = max(0, min(10, int(round(raw_score))))
    feedback = data.get("feedback")
    if not isinstance(feedback, str) or not feedback.strip():
        raise ValueError("invalid feedback")
    feedback = feedback.strip()[:MAX_FEEDBACK_LENGTH]
    raw_points = data.get("key_points")
    key_points: list[str] = []
    if isinstance(raw_points, list):
        for item in raw_points:
            if isinstance(item, str):
                cleaned = item.strip()[:MAX_KEY_POINT_LENGTH]
                if cleaned and cleaned not in key_points:
                    key_points.append(cleaned)
            if len(key_points) >= MAX_KEY_POINTS:
                break
    return {
        "score": score,
        "is_correct": score >= PASS_SCORE,
        "feedback": feedback,
        "key_points": key_points,
    }


def _supports_retry_without_response_format(status: int, body: bytes) -> bool:
    if status != 400:
        return False
    text = body.decode("utf-8", errors="ignore").lower()
    return "response_format" in text or "json_object" in text


class ShortAnswerGrader:
    def __init__(
        self,
        base_url: str,
        api_key: str,
        model: str,
        timeout_seconds: float = 30.0,
        http_client=None,
    ):
        self.base_url = base_url.strip().rstrip("/")
        self.api_key = api_key.strip()
        self.model = model.strip()
        self.timeout_seconds = max(3.0, min(float(timeout_seconds), 120.0))
        self._owns_client = http_client is None
        self.http = http_client or PoolManager(
            timeout=Timeout(connect=5.0, read=self.timeout_seconds),
            retries=Retry(total=0),
        )

    @classmethod
    def from_settings(cls, settings) -> "ShortAnswerGrader":
        return cls(
            base_url=settings.llm_base_url,
            api_key=settings.llm_api_key.get_secret_value(),
            model=settings.llm_model,
            timeout_seconds=settings.llm_timeout_seconds,
        )

    @property
    def is_configured(self) -> bool:
        return bool(self.base_url and self.model)

    def close(self):
        if self._owns_client and hasattr(self.http, "clear"):
            self.http.clear()

    def _endpoint(self) -> str:
        if self.base_url.endswith("/chat/completions"):
            return self.base_url
        return f"{self.base_url}/chat/completions"

    def _request_completion(self, payload: dict):
        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        return self.http.request(
            "POST",
            self._endpoint(),
            body=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
            headers=headers,
            timeout=Timeout(connect=5.0, read=self.timeout_seconds),
        )

    def grade(
        self,
        *,
        prompt: str,
        reference_answer: str,
        submitted_answer: str,
        explanation: str | None = None,
    ) -> dict:
        if not self.is_configured:
            raise AppError(
                503,
                "AI_NOT_CONFIGURED",
                "尚未配置 AI 大模型判分服务，请在 backend/.env 中配置 "
                "LLM_BASE_URL、LLM_API_KEY 和 LLM_MODEL 后重试",
            )
        parts = [
            f"【题目】\n{prompt}",
            f"【参考答案】\n{reference_answer}",
        ]
        if explanation and explanation.strip():
            parts.append(f"【题目解析】\n{explanation.strip()}")
        parts.append(f"【学员作答】\n{submitted_answer}")
        user_content = "\n\n".join(parts)

        payload = {
            "model": self.model,
            "temperature": 0.2,
            "messages": [
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": user_content},
            ],
            "response_format": {"type": "json_object"},
        }
        try:
            response = self._request_completion(payload)
            if _supports_retry_without_response_format(response.status, response.data):
                payload.pop("response_format", None)
                response = self._request_completion(payload)
            if not (200 <= response.status < 300):
                logger.warning("llm_grade_http_error status=%s", response.status)
                raise AppError(503, "SERVICE_UNAVAILABLE", "AI 判分服务暂时不可用，请稍后重试")
            body = json.loads(response.data.decode("utf-8"))
            content = body["choices"][0]["message"]["content"]
            if not isinstance(content, str):
                raise ValueError("content is not string")
            return parse_grading_payload(content)
        except AppError:
            raise
        except Exception as exc:
            # 仅记录异常类型，避免泄露密钥、提示词或上游响应正文。
            logger.warning("llm_grade_failed type=%s", type(exc).__name__)
            raise AppError(503, "SERVICE_UNAVAILABLE", "AI 判分服务暂时不可用，请稍后重试") from exc
