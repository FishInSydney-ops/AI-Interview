"""OpenAI-compatible AI interviewer agent: dynamic selection, 1-2 follow-ups, unified grading."""

import json
import logging

from urllib3 import PoolManager
from urllib3.util import Retry, Timeout

from app.common.errors import AppError
from app.modules.portal.llm import _supports_retry_without_response_format, extract_json_object

logger = logging.getLogger("yunshu.interview_llm")

GRADE_BATCH_SIZE = 5

DIFFICULTY_LABELS = {
    "easy": "简单（基础面试）",
    "medium": "中等（进阶面试）",
    "hard": "困难（高级面试）",
}

DEFAULT_DIMENSIONS = [
    "专业基础",
    "原理深度",
    "实践应用",
    "问题排查",
    "方案设计",
    "表达逻辑",
]

SELECT_FIRST_SYSTEM_PROMPT = (
    "你是云枢智学平台的资深技术面试官。学员刚刚完成了开场自我介绍。\n"
    "请结合学员在自我介绍中提到的技术栈和最近做的项目，"
    "从给定的候选面试题列表中挑选出**最贴合**的第 1 道正式面试题（必须返回候选列表中的 id）。\n"
    "同时生成 1–2 句自然、专业、友善的中文过渡语 reply，"
    "简单回应其背景后自然引出「下面我们正式开始第一道技术问题」。\n"
    "严格禁止自行编题、禁止复述题目正文、禁止任何打分或评价好坏的措辞。\n"
    '只输出合法 JSON 对象：{"question_id": 候选题目id整数, "reply": "自然过渡语"}'
)

NEXT_STEP_WITH_FOLLOWUP_PROMPT = (
    "你是云枢智学平台的资深技术面试官。面试正在进行中，**严禁在面试过程中给学员打分、"
    "透露分数或宣布对错评判**。\n"
    "请结合学员自我介绍、当前主面试题（及参考要点）以及学员已有的初答和追答，决定下一步：\n"
    "- 若回答仍有明显可深挖的细节、原理不够透彻、缺少工程取舍/踩坑场景，"
    '请选择追问：action="followup"，给出 1 句自然简短的承接语 comment 和 1 个聚焦本题的'
    "深入追问问题 followup_question（追问不计入正式题数，切勿跑题或泄露答案）。\n"
    "- 若回答已经足够完整、或学员明确表示不会/不了解/希望跳过，请选择结束本题进入下一题："
    'action="next"，给出 1 句友善自然的过渡语 comment（禁止打分或给分值）。\n'
    "  · 若提供了【下一题候选列表】，请结合自我介绍和刚结束的问答挑选**最相关**的一道题，"
    "把其 id 填入 next_question_id；\n"
    "  · 若未提供下一题候选列表（本题为最后一题），next_question_id 必须为 null。\n"
    "只输出严格合法 JSON 对象，二选一格式：\n"
    '追问：{"action": "followup", "comment": "...", "followup_question": "..."}\n'
    '下一题：{"action": "next", "comment": "...", "next_question_id": 整数或null}'
)

NEXT_STEP_NO_FOLLOWUP_PROMPT = (
    "你是云枢智学平台的资深技术面试官。当前主面试题已达到追问轮次上限，**必须结束本题**，"
    "并且**严禁在面试过程中打分或透露分数**。\n"
    "请给出 1 句简短友善的中文过渡语 comment；\n"
    "- 若提供了【下一题候选列表】，请结合学员自我介绍和本题作答情况挑选**最相关**的一道题，"
    "把其 id 填入 next_question_id；\n"
    "- 若未提供下一题候选列表（本题为最后一题），next_question_id 必须为 null。\n"
    '只输出严格合法 JSON 对象：{"action": "next", "comment": "...", '
    '"next_question_id": 整数或null}'
)

BATCH_GRADE_SYSTEM_PROMPT = (
    "你是云枢智学平台的资深技术面试阅卷官。整场 AI 模拟面试已全部结束，"
    "现在请你统一对以下所有已作答的主面试题进行客观、公正、严格的评分。\n"
    "请综合每道题的题目要求、参考要点（如有）、学员初答以及全部追问与追答综合评定：\n"
    "评分标准（0–10 整数）：\n"
    "- 9–10：核心要点完整、原理深入、能结合场景与追问作出扎实回答。\n"
    "- 6–8：命中主要核心要点，基本正确，略有遗漏。\n"
    "- 3–5：仅答出部分次要概念，关键要点缺失或存在明显偏差。\n"
    "- 0–2：明显错误、答非所问、敷衍或基本未作答。\n"
    "注意：results 必须严格覆盖输入中给出的每一个 question_order，"
    "不要遗漏或新增题号，key_points 最多 6 条。\n"
    "只输出严格合法 JSON 对象，格式如下：\n"
    '{"results": [{"question_order": 题号整数, "score": 0到10整数, '
    '"feedback": "简洁具体的中文点评（综合初答与追答）", '
    '"key_points": ["要点1", "要点2"]}]}'
)

REPORT_SYSTEM_PROMPT = (
    "你是云枢智学平台的技术面试评估专家。请根据整场面试的题干、学员回答、多轮追问追答与"
    "统一评分点评，生成客观、有指导价值的中文面试评估报告。\n"
    "注意：\n"
    "- dimensions 必须恰好包含 6 个维度（每项 name 不超过 8 字，score 为 0–100 整数）。\n"
    "- strengths 给出 2–4 条具体优点。\n"
    "- weaknesses 给出 2–4 条待提升项，每项包含 issue（问题描述）与 "
    "advice（一句可执行的学习建议，不要写站内链接或跳转）。\n"
    "- suggestions 给出 3–4 条纯文字改进建议。\n"
    "- improvement_cards 包含 questions、courses、retry 三段简短纯文字建议。\n"
    "只输出严格合法 JSON 对象，格式如下：\n"
    '{"summary": "整体表现概述", '
    '"dimensions": [{"name": "专业基础", "score": 80}, ...共6项], '
    '"strengths": ["..."], '
    '"weaknesses": [{"issue": "...", "advice": "..."}], '
    '"suggestions": ["..."], '
    '"improvement_cards": {"questions": "...", "courses": "...", "retry": "..."}}'
)


def _clean_text(value: object, max_len: int) -> str:
    if not isinstance(value, str):
        return ""
    return value.strip()[:max_len]


def _clean_str_list(value: object, *, max_items: int, max_len: int) -> list[str]:
    if not isinstance(value, list):
        return []
    result: list[str] = []
    for item in value:
        cleaned = _clean_text(item, max_len)
        if cleaned and cleaned not in result:
            result.append(cleaned)
        if len(result) >= max_items:
            break
    return result


def _clamp_int(value: object, minimum: int, maximum: int) -> int:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError("invalid numeric value")
    return max(minimum, min(maximum, int(round(value))))


def _normalize_followups(item: dict) -> list[dict]:
    raw = item.get("followups_json")
    if isinstance(raw, list) and raw:
        cleaned = []
        for entry in raw:
            if isinstance(entry, dict) and entry.get("question"):
                cleaned.append(
                    {
                        "question": str(entry["question"]),
                        "answer": str(entry["answer"]) if entry.get("answer") else None,
                    }
                )
        if cleaned:
            return cleaned
    if item.get("followup_question"):
        return [
            {
                "question": str(item["followup_question"]),
                "answer": str(item["followup_answer"]) if item.get("followup_answer") else None,
            }
        ]
    return []


def _format_candidate_lines(candidates: list[dict]) -> str:
    lines = []
    for cand in candidates:
        tags = cand.get("tags") or []
        tag_str = "、".join(str(t) for t in tags[:6]) if isinstance(tags, list) else ""
        prompt_preview = " ".join(str(cand["prompt"]).split())[:100]
        parts = [
            f"id={cand['id']}",
            f"难度={cand['difficulty']}",
            f"主题={cand.get('topic') or '综合'}",
        ]
        if tag_str:
            parts.append(f"标签={tag_str}")
        parts.append(f"摘要={prompt_preview}")
        lines.append("- " + " | ".join(parts))
    return "\n".join(lines)


def _pick_valid_id(raw_id: object, valid_ids: list[int]) -> int:
    if not valid_ids:
        raise ValueError("empty valid_ids")
    if isinstance(raw_id, int) and not isinstance(raw_id, bool) and raw_id in valid_ids:
        return raw_id
    if isinstance(raw_id, str) and raw_id.strip().isdigit():
        parsed = int(raw_id.strip())
        if parsed in valid_ids:
            return parsed
    # Safe fallback to the highest-ranked pre-filtered candidate if LLM drifts.
    return valid_ids[0]


def parse_selection_payload(raw_text: str, *, valid_ids: list[int]) -> dict:
    data = extract_json_object(raw_text)
    reply = _clean_text(data.get("reply"), 600)
    if not reply:
        reply = "感谢你的自我介绍，下面我们正式开始第一道技术问题。"
    selected_id = _pick_valid_id(data.get("question_id"), valid_ids)
    return {"question_id": selected_id, "reply": reply}


def parse_next_step_payload(
    raw_text: str,
    *,
    allow_followup: bool,
    valid_next_ids: list[int],
) -> dict:
    data = extract_json_object(raw_text)
    action = _clean_text(data.get("action"), 20).lower()
    comment = _clean_text(data.get("comment"), 500)

    if action == "followup" and allow_followup:
        followup_question = _clean_text(data.get("followup_question"), 600)
        if not followup_question:
            raise ValueError("missing followup_question")
        return {
            "action": "followup",
            "comment": comment or "好的，针对你提到的这一点，我想继续深入问一下：",
            "followup_question": followup_question,
        }
    if action == "followup" and not allow_followup:
        raise ValueError("followup not allowed beyond max rounds")
    if action not in {"next", ""}:
        raise ValueError("invalid next step action")

    next_id = (
        _pick_valid_id(data.get("next_question_id"), valid_next_ids) if valid_next_ids else None
    )
    default_comment = (
        "好的，这一题我已记录下来，我们进入下一题。"
        if valid_next_ids
        else "好的，所有面试问题已回答完毕，下面开始为你统一评分并生成报告。"
    )
    return {
        "action": "next",
        "comment": comment or default_comment,
        "next_question_id": next_id,
    }


def parse_batch_grades_payload(raw_text: str, *, expected_orders: list[int]) -> list[dict]:
    data = extract_json_object(raw_text)
    raw_results = data.get("results")
    if not isinstance(raw_results, list):
        raise ValueError("results must be a list")

    by_order: dict[int, dict] = {}
    for entry in raw_results:
        if not isinstance(entry, dict):
            continue
        raw_order = entry.get("question_order")
        if isinstance(raw_order, bool) or not isinstance(raw_order, (int, float)):
            continue
        order = int(raw_order)
        if order not in expected_orders:
            continue
        score = _clamp_int(entry.get("score"), 0, 10)
        feedback = _clean_text(entry.get("feedback"), 2000)
        if not feedback:
            raise ValueError(f"missing feedback for order {order}")
        key_points = _clean_str_list(entry.get("key_points"), max_items=6, max_len=80)
        by_order[order] = {
            "question_order": order,
            "score": score,
            "feedback": feedback,
            "key_points": key_points,
        }

    missing = [order for order in expected_orders if order not in by_order]
    if missing:
        raise ValueError(f"missing grades for orders: {missing}")
    return [by_order[order] for order in expected_orders]


def parse_report_payload(raw_text: str, *, total_score: int) -> dict:
    data = extract_json_object(raw_text)
    summary = _clean_text(data.get("summary"), 600) or f"本次面试综合得分 {total_score} 分。"

    dimensions: list[dict] = []
    raw_dims = data.get("dimensions")
    if isinstance(raw_dims, list):
        for item in raw_dims:
            if not isinstance(item, dict):
                continue
            name = _clean_text(item.get("name"), 20)
            if not name:
                continue
            try:
                dim_score = _clamp_int(item.get("score"), 0, 100)
            except ValueError:
                continue
            dimensions.append({"name": name, "score": dim_score})
            if len(dimensions) == 6:
                break
    existing_names = {d["name"] for d in dimensions}
    for name in DEFAULT_DIMENSIONS:
        if len(dimensions) >= 6:
            break
        if name not in existing_names:
            dimensions.append({"name": name, "score": total_score})
            existing_names.add(name)

    strengths = _clean_str_list(data.get("strengths"), max_items=5, max_len=240)
    weaknesses: list[dict] = []
    raw_weak = data.get("weaknesses")
    if isinstance(raw_weak, list):
        for item in raw_weak:
            if not isinstance(item, dict):
                continue
            issue = _clean_text(item.get("issue"), 240)
            advice = _clean_text(item.get("advice"), 240)
            if issue:
                weaknesses.append(
                    {
                        "issue": issue,
                        "advice": advice or "建议结合实际项目场景复盘核心概念与取舍思路。",
                    }
                )
            if len(weaknesses) >= 5:
                break
    suggestions = _clean_str_list(data.get("suggestions"), max_items=5, max_len=280)

    raw_cards = data.get("improvement_cards")
    raw_cards = raw_cards if isinstance(raw_cards, dict) else {}
    improvement_cards = {
        "questions": _clean_text(raw_cards.get("questions"), 240)
        or "围绕本次低分题目对应的知识点，前往题库中心巩固基础与高频题型。",
        "courses": _clean_text(raw_cards.get("courses"), 240)
        or "按本次面试方向进入学习路线，系统补齐薄弱模块后再进阶。",
        "retry": _clean_text(raw_cards.get("retry"), 240)
        or "复盘本场问答与点评后，可在同一方向再模拟一场或尝试更高难度。",
    }

    if not strengths:
        strengths = ["能够围绕问题组织思路并完成本场模拟面试"]
    if not weaknesses:
        weaknesses = [
            {
                "issue": "部分技术细节的深度与场景结合还可以进一步打磨",
                "advice": "建议按「核心原理 → 实战案例 → 边界取舍」的结构组织表达。",
            }
        ]
    if not suggestions:
        suggestions = [
            "针对本次得分偏低的知识点重新梳理概念边界与常见踩坑点",
            "练习用分层结构口头讲述项目中的技术选型理由",
            "结合学习路线和题库练习形成周期性复盘节奏",
        ]

    return {
        "summary": summary,
        "dimensions": dimensions,
        "strengths": strengths,
        "weaknesses": weaknesses,
        "suggestions": suggestions,
        "improvement_cards": improvement_cards,
    }


def build_fallback_report(
    *,
    subject_name: str,
    difficulty: str,
    total_score: int,
    accuracy_rate: int,
    items: list[dict],
) -> dict:
    diff_label = DIFFICULTY_LABELS.get(difficulty, difficulty)
    scored = [item for item in items if item.get("ai_score") is not None]
    strong = sorted(scored, key=lambda x: x["ai_score"], reverse=True)
    weak = sorted(scored, key=lambda x: x["ai_score"])

    topic_scores: dict[str, list[int]] = {}
    for item in scored:
        topic = (item.get("topic_snapshot") or "").strip() or "综合技术"
        topic_scores.setdefault(topic, []).append(int(item["ai_score"]) * 10)

    dimensions: list[dict] = []
    for topic, values in list(topic_scores.items())[:6]:
        dimensions.append({"name": topic[:12], "score": int(round(sum(values) / len(values)))})
    existing = {d["name"] for d in dimensions}
    for name in DEFAULT_DIMENSIONS:
        if len(dimensions) >= 6:
            break
        if name not in existing:
            dimensions.append({"name": name, "score": total_score})
            existing.add(name)

    strengths = [
        f"第 {item['question_order']} 题表现较好（{item['ai_score']}/10 分）："
        f"{(item.get('topic_snapshot') or item['prompt_snapshot'])[:24]}"
        for item in strong[:3]
        if item["ai_score"] >= 6
    ]
    if not strengths:
        strengths = [f"顺利完成了「{subject_name}」{diff_label}的模拟面试训练"]

    weaknesses = [
        {
            "issue": (
                f"第 {item['question_order']} 题（{item['ai_score']}/10 分）掌握不够扎实："
                f"{(item.get('topic_snapshot') or item['prompt_snapshot'])[:24]}"
            ),
            "advice": "建议结合本题点评与参考要点重新梳理核心原理，并尝试口头复述。",
        }
        for item in weak[:3]
        if item["ai_score"] < 8
    ]
    if not weaknesses:
        weaknesses = [
            {
                "issue": "整体表现稳定，可进一步挑战更高难度的综合场景题",
                "advice": "在回答中补充性能指标、容灾方案与架构权衡，提升资深感。",
            }
        ]

    return {
        "summary": (
            f"本次「{subject_name}」{diff_label}共完成 {len(scored)} 道题目，"
            f"综合评分 {total_score} 分，达标率 {accuracy_rate}%。"
            "（报告摘要由系统依据统一评分结果自动汇总生成）"
        ),
        "dimensions": dimensions,
        "strengths": strengths,
        "weaknesses": weaknesses,
        "suggestions": [
            "优先复盘本场得分低于 7 分的题目及 AI 评语中的关键要点",
            "练习先给出结论和框架，再结合实际项目展开技术细节",
            "保持定期模拟面试，对比同方向得分趋势追踪进步",
        ],
        "improvement_cards": {
            "questions": "前往题库中心练习本次低分主题的相关题目，巩固核心知识点。",
            "courses": f"按「{subject_name}」学习路线顺序补齐薄弱环节。",
            "retry": "复盘本场对话与点评后，再用同方向再练一场对比提升幅度。",
        },
    }


class InterviewAgent:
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
        self.timeout_seconds = max(5.0, min(float(timeout_seconds), 120.0))
        self._owns_client = http_client is None
        self.http = http_client or PoolManager(
            timeout=Timeout(connect=5.0, read=self.timeout_seconds),
            retries=Retry(total=0),
        )

    @classmethod
    def from_settings(cls, settings) -> "InterviewAgent":
        return cls(
            base_url=settings.llm_base_url,
            api_key=settings.llm_api_key.get_secret_value(),
            model=settings.llm_model,
            timeout_seconds=max(float(settings.llm_timeout_seconds), 45.0),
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

    def _chat_json(self, system_prompt: str, user_content: str, *, temperature: float = 0.3) -> str:
        if not self.is_configured:
            raise AppError(
                503,
                "AI_NOT_CONFIGURED",
                "尚未配置 AI 大模型面试服务，请在 backend/.env 中配置 "
                "LLM_BASE_URL、LLM_API_KEY 和 LLM_MODEL 后重试",
            )
        payload = {
            "model": self.model,
            "temperature": temperature,
            "messages": [
                {"role": "system", "content": system_prompt},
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
                logger.warning("interview_llm_http_error status=%s", response.status)
                raise AppError(503, "SERVICE_UNAVAILABLE", "AI 面试服务暂时不可用，请稍后重试")
            body = json.loads(response.data.decode("utf-8"))
            content = body["choices"][0]["message"]["content"]
            if not isinstance(content, str):
                raise ValueError("content is not string")
            return content
        except AppError:
            raise
        except Exception as exc:
            logger.warning("interview_llm_failed type=%s", type(exc).__name__)
            raise AppError(503, "SERVICE_UNAVAILABLE", "AI 面试服务暂时不可用，请稍后重试") from exc

    def select_first_question(
        self,
        *,
        subject_name: str,
        difficulty: str,
        student_intro: str,
        candidates: list[dict],
    ) -> dict:
        valid_ids = [int(c["id"]) for c in candidates]
        user_content = (
            f"【面试方向】{subject_name}\n"
            f"【目标难度】{DIFFICULTY_LABELS.get(difficulty, difficulty)}\n"
            f"【学员自我介绍】\n{student_intro[:1500]}\n\n"
            f"【候选面试题列表（仅从中选择一个 id）】\n{_format_candidate_lines(candidates)}"
        )
        raw = self._chat_json(SELECT_FIRST_SYSTEM_PROMPT, user_content, temperature=0.35)
        try:
            return parse_selection_payload(raw, valid_ids=valid_ids)
        except Exception as exc:
            logger.warning("interview_select_first_parse_failed type=%s", type(exc).__name__)
            raise AppError(503, "SERVICE_UNAVAILABLE", "AI 面试选题响应异常，请稍后重试") from exc

    def decide_next_step(
        self,
        *,
        subject_name: str,
        difficulty: str,
        student_intro: str | None,
        current_item: dict,
        allow_followup: bool,
        followup_count: int,
        max_followups: int,
        next_candidates: list[dict],
    ) -> dict:
        valid_next_ids = [int(c["id"]) for c in next_candidates]
        parts = [
            f"【面试方向】{subject_name}",
            f"【目标难度】{DIFFICULTY_LABELS.get(difficulty, difficulty)}",
            f"【本题已追问轮数】{followup_count} / {max_followups}",
        ]
        if student_intro:
            parts.append(f"【学员自我介绍】\n{student_intro[:800]}")
        parts.append(
            f"【当前主面试题（第 {current_item['question_order']} 题）】\n"
            f"{current_item['prompt_snapshot']}"
        )
        if current_item.get("reference_answer_snapshot"):
            parts.append(
                f"【参考要点（仅供判断是否追问，切勿泄露）】\n"
                f"{str(current_item['reference_answer_snapshot'])[:1500]}"
            )
        parts.append(f"【学员初答】\n{current_item.get('initial_answer') or ''}")

        followups = _normalize_followups(current_item)
        for idx, fu in enumerate(followups, start=1):
            parts.append(f"【第 {idx} 轮追问】\n{fu['question']}")
            if fu.get("answer"):
                parts.append(f"【第 {idx} 轮追答】\n{fu['answer']}")

        if next_candidates:
            parts.append(
                "【下一题候选列表（如结束本题进入下一题，请从中选择最贴合的一个 id）】\n"
                + _format_candidate_lines(next_candidates)
            )
        else:
            parts.append("【下一题候选列表】无（本题已是最后一题）")

        system_prompt = (
            NEXT_STEP_WITH_FOLLOWUP_PROMPT if allow_followup else NEXT_STEP_NO_FOLLOWUP_PROMPT
        )
        raw = self._chat_json(system_prompt, "\n\n".join(parts), temperature=0.35)
        try:
            return parse_next_step_payload(
                raw, allow_followup=allow_followup, valid_next_ids=valid_next_ids
            )
        except Exception as exc:
            logger.warning("interview_next_step_parse_failed type=%s", type(exc).__name__)
            raise AppError(503, "SERVICE_UNAVAILABLE", "AI 面试响应异常，请稍后重试") from exc

    def grade_all_items(
        self,
        *,
        subject_name: str,
        difficulty: str,
        student_intro: str | None,
        items: list[dict],
    ) -> list[dict]:
        all_results: list[dict] = []
        for start in range(0, len(items), GRADE_BATCH_SIZE):
            batch = items[start : start + GRADE_BATCH_SIZE]
            expected_orders = [int(item["question_order"]) for item in batch]
            parts = [
                f"【面试方向】{subject_name}",
                f"【目标难度】{DIFFICULTY_LABELS.get(difficulty, difficulty)}",
            ]
            if student_intro:
                parts.append(f"【学员自我介绍（仅作背景参考）】\n{student_intro[:600]}")
            for item in batch:
                block = [
                    f"=== question_order: {item['question_order']} ===",
                    f"主题：{item.get('topic_snapshot') or '综合'} | "
                    f"难度：{item['difficulty_snapshot']}",
                    f"题目：{item['prompt_snapshot'][:1000]}",
                ]
                if item.get("reference_answer_snapshot"):
                    block.append(f"参考答案：{str(item['reference_answer_snapshot'])[:1500]}")
                block.append(f"学员初答：{(item.get('initial_answer') or '')[:1200]}")
                for idx, fu in enumerate(_normalize_followups(item), start=1):
                    block.append(f"追问 {idx}：{fu['question'][:400]}")
                    block.append(f"追答 {idx}：{(fu.get('answer') or '（未追答）')[:800]}")
                parts.append("\n".join(block))
            raw = self._chat_json(BATCH_GRADE_SYSTEM_PROMPT, "\n\n".join(parts), temperature=0.2)
            try:
                all_results.extend(parse_batch_grades_payload(raw, expected_orders=expected_orders))
            except Exception as exc:
                logger.warning("interview_batch_grade_parse_failed type=%s", type(exc).__name__)
                raise AppError(
                    503, "SERVICE_UNAVAILABLE", "AI 统一评分响应异常，请点击结束并重试评分"
                ) from exc
        return all_results

    def generate_report(
        self,
        *,
        subject_name: str,
        difficulty: str,
        duration_seconds: int,
        total_score: int,
        accuracy_rate: int,
        items: list[dict],
    ) -> dict:
        lines = [
            f"【面试方向】{subject_name}",
            f"【面试难度】{DIFFICULTY_LABELS.get(difficulty, difficulty)}",
            f"【用时】{max(1, duration_seconds // 60)} 分钟",
            f"【已统计综合分】{total_score} / 100",
            f"【达标率（≥6分）】{accuracy_rate}%",
            "【逐题问答与统一评分记录】",
        ]
        for item in items:
            if item.get("ai_score") is None:
                continue
            block = [
                f"第 {item['question_order']} 题"
                f"（主题：{item.get('topic_snapshot') or '综合'}，"
                f"难度：{item['difficulty_snapshot']}，得分：{item['ai_score']}/10）",
                f"题目：{item['prompt_snapshot'][:400]}",
                f"初答：{(item.get('initial_answer') or '')[:600]}",
            ]
            for idx, fu in enumerate(_normalize_followups(item), start=1):
                block.append(f"追问 {idx}：{fu['question'][:300]}")
                if fu.get("answer"):
                    block.append(f"追答 {idx}：{fu['answer'][:500]}")
            if item.get("ai_feedback"):
                block.append(f"点评：{item['ai_feedback'][:400]}")
            lines.append("\n".join(block))
        raw = self._chat_json(REPORT_SYSTEM_PROMPT, "\n\n".join(lines), temperature=0.3)
        try:
            return parse_report_payload(raw, total_score=total_score)
        except Exception as exc:
            logger.warning("interview_report_parse_failed type=%s", type(exc).__name__)
            raise AppError(503, "SERVICE_UNAVAILABLE", "AI 面试报告生成异常，请稍后重试") from exc
