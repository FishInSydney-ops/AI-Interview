"""MySQL integration tests for dynamic question picking, 1-2 follow-ups, unified post-scoring."""

import os
from datetime import timedelta

import pymupdf
import pytest
from sqlalchemy import insert, update
from test_admin_auth_mysql import api, resources  # noqa: F401
from test_portal_auth_mysql import HEADERS, LOGIN, PASSWORD, REGISTER, post

from app.infrastructure import models as m
from app.modules.admin_auth.security import utc_now
from app.modules.portal.interview_service import FIXED_INTRO_QUESTION
from app.modules.students.statistics import learning_statistics

pytestmark = pytest.mark.skipif(not os.environ.get("MYSQL_TEST_DATABASE"), reason="需要独立数据库")
PORTAL = "/api/v1/portal"


class FakeDynamicInterviewAgent:
    def __init__(self, *, followups_per_q: int = 2, scores: dict[int, int] | None = None):
        self.is_configured = True
        self.followups_per_q = followups_per_q
        self.scores = scores or {1: 8, 2: 9}
        self.calls: list[str] = []
        self.selected_ids: list[int] = []

    def close(self):
        pass

    def select_first_question(self, *, candidates, student_intro, **kwargs):
        self.calls.append("select_first")
        # Pick the RAG question if present to confirm dynamic matching.
        chosen = next((c for c in candidates if "RAG" in c["prompt"]), candidates[0])
        self.selected_ids.append(chosen["id"])
        return {
            "question_id": chosen["id"],
            "reply": "谢谢你的自我介绍，下面我们从你提到的 RAG 开始。",
        }

    def decide_next_step(
        self, *, allow_followup, followup_count, next_candidates, current_item, **kwargs
    ):
        self.calls.append(f"decide:q{current_item['question_order']}:fu{followup_count}")
        if allow_followup and followup_count < self.followups_per_q:
            return {
                "action": "followup",
                "comment": "继续深入一下：",
                "followup_question": f"第 {followup_count + 1} 轮追问：线上如何做监控和兜底？",
            }
        next_id = next_candidates[0]["id"] if next_candidates else None
        if next_id is not None:
            self.selected_ids.append(next_id)
        return {
            "action": "next",
            "comment": "好的，这一题我已记录下来。" if next_id else "全部题目作答完成。",
            "next_question_id": next_id,
        }

    def grade_all_items(self, *, items, **kwargs):
        self.calls.append(f"grade_all:{len(items)}")
        return [
            {
                "question_order": item["question_order"],
                "score": self.scores.get(item["question_order"], 8),
                "feedback": f"第 {item['question_order']} 题统一评分完成。",
                "key_points": ["核心要点", "追答完整"],
            }
            for item in items
        ]

    def generate_report(self, **kwargs):
        self.calls.append("report")
        return {
            "summary": "整体表现扎实，具备良好的工程思维。",
            "dimensions": [
                {"name": "专业基础", "score": 85},
                {"name": "原理深度", "score": 80},
                {"name": "实践应用", "score": 82},
                {"name": "问题排查", "score": 78},
                {"name": "方案设计", "score": 76},
                {"name": "表达逻辑", "score": 86},
            ],
            "strengths": ["表述清晰有条理"],
            "weaknesses": [{"issue": "异常处理可更细化", "advice": "补充降级与监控思路"}],
            "suggestions": ["多结合生产案例复盘"],
            "improvement_cards": {
                "questions": "巩固高频场景题",
                "courses": "按路线复习进阶模块",
                "retry": "下次尝试困难难度",
            },
        }


def seed_subjects(engine):
    now = utc_now()
    with engine.begin() as db:
        empty_id = db.execute(
            insert(m.subject).values(
                name="空题库方向", sort_order=1, created_at=now, updated_at=now
            )
        ).inserted_primary_key[0]
        full_id = db.execute(
            insert(m.subject).values(
                name="AI工程方向", sort_order=2, created_at=now, updated_at=now
            )
        ).inserted_primary_key[0]
        q_ids = []
        prompts = [
            ("Agent工具调用如何做超时与重试？", "hard", "Agent"),
            ("RAG 检索增强中如何提高召回准确率？", "medium", "RAG"),
        ]
        for idx, (prompt, diff, topic) in enumerate(prompts, start=1):
            qid = db.execute(
                insert(m.interview_question).values(
                    subject_id=full_id,
                    prompt=prompt,
                    reference_answer=f"参考答案 {idx}",
                    topic=topic,
                    difficulty=diff,
                    tags=[topic],
                    status="published",
                    content_hash=f"hash-{idx}",
                    created_at=now,
                    updated_at=now,
                )
            ).inserted_primary_key[0]
            q_ids.append(qid)
        db.execute(
            insert(m.interview_question).values(
                subject_id=full_id,
                prompt="草稿题不可抽取",
                reference_answer="draft",
                topic="草稿",
                difficulty="medium",
                status="draft",
                content_hash="hash-draft",
                created_at=now,
                updated_at=now,
            )
        )
        return empty_id, full_id, q_ids


def test_fixed_intro_dynamic_pick_two_followups_and_unified_scoring(api):  # noqa: F811
    client, engine = api
    empty_id, full_id, (q_agent_id, q_rag_id) = seed_subjects(engine)
    fake_agent = FakeDynamicInterviewAgent(followups_per_q=2, scores={1: 8, 2: 9})
    client.app.state.interview_agent = fake_agent

    creds = dict(username="ivdyn1", password=PASSWORD)
    student_id = post(client, REGISTER, 201, **creds)["id"]
    post(client, LOGIN, **creds)

    # Empty direction still rejected.
    empty_res = client.post(
        PORTAL + "/interviews",
        headers=HEADERS,
        json={"subject_id": empty_id, "difficulty": "medium", "question_count": 3},
    )
    assert empty_res.status_code == 409 and empty_res.json()["code"] == "EMPTY_INTERVIEW_BANK"

    # Session creation: fixed intro, zero pre-drawn items, capped at available_count=2.
    created = client.post(
        PORTAL + "/interviews",
        headers=HEADERS,
        json={"subject_id": full_id, "difficulty": "medium", "question_count": 5},
    )
    assert created.status_code == 201, created.text
    detail = created.json()["data"]
    sid = detail["session"]["id"]
    assert detail["session"]["has_intro"] is True
    assert detail["session"]["phase"] == "intro"
    assert detail["session"]["question_count"] == 2
    assert detail["items"] == []
    assert FIXED_INTRO_QUESTION in detail["messages"][0]["content"]
    assert "参考答案" not in created.text

    # Submit intro -> dynamically picks RAG question as Q1 (does not count intro).
    d = client.post(
        f"{PORTAL}/interviews/{sid}/messages",
        headers=HEADERS,
        json={"content": "我有两年经验，最近做了企业级 RAG 知识库项目。", "elapsed_seconds": 15},
    ).json()["data"]
    assert d["session"]["phase"] == "question"
    assert d["session"]["current_order"] == 1
    assert d["session"]["answered_count"] == 0
    assert len(d["items"]) == 1
    assert "RAG" in d["items"][0]["prompt"]
    assert fake_agent.selected_ids[0] == q_rag_id
    assert d["average_score"] is None

    # Q1 initial answer -> follow-up round 1 (no score yet).
    d = client.post(
        f"{PORTAL}/interviews/{sid}/messages",
        headers=HEADERS,
        json={"content": "我会做分块和向量召回。", "elapsed_seconds": 30},
    ).json()["data"]
    assert d["session"]["phase"] == "followup"
    assert d["session"]["current_order"] == 1
    assert d["session"]["answered_count"] == 0
    assert d["items"][0]["followup_count"] == 1
    assert d["items"][0]["ai_score"] is None
    assert d["average_score"] is None

    # Q1 follow-up 1 answer -> follow-up round 2 (still Q1, still no score).
    d = client.post(
        f"{PORTAL}/interviews/{sid}/messages",
        headers=HEADERS,
        json={"content": "加入 Rerank 重排和 Prometheus 监控。", "elapsed_seconds": 50},
    ).json()["data"]
    assert d["session"]["phase"] == "followup"
    assert d["session"]["current_order"] == 1
    assert d["session"]["answered_count"] == 0
    assert d["items"][0]["followup_count"] == 2
    assert len(d["items"][0]["followups"]) == 2
    assert d["items"][0]["ai_score"] is None

    # Q1 follow-up 2 answer -> max rounds reached -> dynamically picks Q2 (Agent), NO grading yet!
    d = client.post(
        f"{PORTAL}/interviews/{sid}/messages",
        headers=HEADERS,
        json={"content": "超时时降级返回原始 TopK。", "elapsed_seconds": 75},
    ).json()["data"]
    assert d["session"]["phase"] == "question"
    assert d["session"]["current_order"] == 2
    assert d["session"]["answered_count"] == 1
    assert len(d["items"]) == 2
    assert d["items"][0]["status"] == "answered"
    assert d["items"][0]["ai_score"] is None
    assert d["average_score"] is None
    assert fake_agent.selected_ids[1] == q_agent_id
    assert all(m["message_type"] != "evaluation" for m in d["messages"])
    assert not any(c.startswith("grade_all:") for c in fake_agent.calls)

    # Answer Q2 with 0 follow-ups -> finishes and calls unified batch grading ONCE.
    fake_agent.followups_per_q = 0
    d = client.post(
        f"{PORTAL}/interviews/{sid}/messages",
        headers=HEADERS,
        json={"content": "设置幂等重试与退避策略。", "elapsed_seconds": 110},
    ).json()["data"]
    assert d["completed"] is True
    assert d["session"]["status"] == "completed"
    assert d["session"]["total_score"] == 85
    assert d["session"]["accuracy_rate"] == 100
    assert d["items"][0]["ai_score"] == 8
    assert d["items"][1]["ai_score"] == 9
    assert "grade_all:2" in fake_agent.calls

    # PDF contains both follow-up rounds and unified grades.
    pdf_res = client.get(f"{PORTAL}/interviews/{sid}/report.pdf")
    assert pdf_res.status_code == 200
    assert pdf_res.headers["content-type"] == "application/pdf"
    doc = pymupdf.open(stream=pdf_res.content, filetype="pdf")
    try:
        pdf_text = "\n".join(p.get_text() for p in doc)
    finally:
        doc.close()
    assert "追问（第 1 轮）" in pdf_text
    assert "追问（第 2 轮）" in pdf_text
    assert "统一评分完成" in pdf_text

    # Admin statistics reflects real completed interview count.
    with engine.connect() as db:
        assert learning_statistics(db, [student_id])[student_id]["interview_count"] == 1

    # 2nd interview on the SAME day STILL starts with the fixed intro prompt!
    cfg2 = client.get(PORTAL + "/interviews/config").json()["data"]
    assert cfg2["will_ask_intro"] is True
    assert cfg2["today_remaining_count"] == 2
    s2 = client.post(
        PORTAL + "/interviews",
        headers=HEADERS,
        json={"subject_id": full_id, "difficulty": "hard", "question_count": 3},
    ).json()["data"]
    sid2 = s2["session"]["id"]
    assert s2["session"]["has_intro"] is True
    assert s2["session"]["phase"] == "intro"
    assert FIXED_INTRO_QUESTION in s2["messages"][0]["content"]

    # Finish early with 0 answered main questions -> abandoned, quota unchanged.
    fin0 = client.post(
        f"{PORTAL}/interviews/{sid2}/finish", headers=HEADERS, json={"elapsed_seconds": 10}
    ).json()["data"]
    assert fin0["report_ready"] is False
    assert fin0["session"]["status"] == "abandoned"
    assert client.get(PORTAL + "/interviews/config").json()["data"]["today_used_count"] == 1

    # Early finish after initial answer during followup -> grades that question & computes trend.
    fake_agent.followups_per_q = 1
    fake_agent.scores = {1: 10}
    s3 = client.post(
        PORTAL + "/interviews",
        headers=HEADERS,
        json={"subject_id": full_id, "difficulty": "medium", "question_count": 3},
    ).json()["data"]
    sid3 = s3["session"]["id"]
    client.post(
        f"{PORTAL}/interviews/{sid3}/messages",
        headers=HEADERS,
        json={"content": "自我介绍", "elapsed_seconds": 10},
    )
    client.post(
        f"{PORTAL}/interviews/{sid3}/messages",
        headers=HEADERS,
        json={"content": "初步回答", "elapsed_seconds": 20},
    )
    fin3 = client.post(
        f"{PORTAL}/interviews/{sid3}/finish", headers=HEADERS, json={"elapsed_seconds": 35}
    ).json()["data"]
    assert fin3["report_ready"] is True
    report3 = client.get(f"{PORTAL}/interviews/{sid3}/report").json()["data"]
    assert report3["session"]["total_score"] == 100
    assert report3["trend"]["previous_score"] == 85
    assert report3["trend"]["delta"] == 15

    # 3rd counted interview reaches daily quota = 3.
    fake_agent.followups_per_q = 0
    s4 = client.post(
        PORTAL + "/interviews",
        headers=HEADERS,
        json={"subject_id": full_id, "difficulty": "easy", "question_count": 3},
    ).json()["data"]
    sid4 = s4["session"]["id"]
    client.post(
        f"{PORTAL}/interviews/{sid4}/messages",
        headers=HEADERS,
        json={"content": "自我介绍", "elapsed_seconds": 10},
    )
    client.post(
        f"{PORTAL}/interviews/{sid4}/messages",
        headers=HEADERS,
        json={"content": "回答一题", "elapsed_seconds": 20},
    )
    client.post(f"{PORTAL}/interviews/{sid4}/finish", headers=HEADERS, json={"elapsed_seconds": 25})
    quota_err = client.post(
        PORTAL + "/interviews",
        headers=HEADERS,
        json={"subject_id": full_id, "difficulty": "medium", "question_count": 3},
    )
    assert quota_err.status_code == 429 and quota_err.json()["code"] == "DAILY_QUOTA_EXCEEDED"

    # Next day resets quota.
    yesterday = utc_now() - timedelta(days=2)
    with engine.begin() as db:
        db.execute(
            update(m.interview_session)
            .where(m.interview_session.c.student_id == student_id)
            .values(started_at=yesterday)
        )
        db.execute(
            update(m.interview_session)
            .where(
                m.interview_session.c.student_id == student_id,
                m.interview_session.c.status == "completed",
            )
            .values(completed_at=yesterday)
        )
    assert client.get(PORTAL + "/interviews/config").json()["data"]["today_remaining_count"] == 3

    # Cross-student isolation.
    client.delete(PORTAL + "/auth/session", headers=HEADERS)
    other = dict(username="ivdyn2", password=PASSWORD)
    post(client, REGISTER, 201, **other)
    post(client, LOGIN, **other)
    assert client.get(f"{PORTAL}/interviews/{sid}/report").status_code == 404
    assert client.get(f"{PORTAL}/interviews/{sid}/report.pdf").status_code == 404
