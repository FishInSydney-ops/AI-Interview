import os

import pytest
from sqlalchemy import insert, select, update
from test_admin_auth_mysql import api, resources  # noqa: F401
from test_portal_auth_mysql import HEADERS, LOGIN, PASSWORD, REGISTER, post

from app.common.errors import AppError
from app.infrastructure import models as m
from app.modules.admin_auth.security import utc_now
from app.modules.subjects.service import SubjectService

pytestmark = pytest.mark.skipif(not os.environ.get("MYSQL_TEST_DATABASE"), reason="需要独立数据库")
PORTAL = "/api/v1/portal"


class FakeGrader:
    def __init__(self, score=8, fail=False):
        self.score = score
        self.fail = fail
        self.calls = 0

    def grade(self, *, prompt, reference_answer, submitted_answer, explanation=None):
        self.calls += 1
        if self.fail:
            raise AppError(503, "SERVICE_UNAVAILABLE", "AI 判分服务暂时不可用")
        return {
            "score": self.score,
            "is_correct": self.score >= 6,
            "feedback": f"测试评语：{self.score} 分",
            "key_points": ["核心要点"],
        }


def seed_bank(engine):
    now = utc_now()
    with engine.begin() as db:
        subject_id = db.execute(
            insert(m.subject).values(name="测试学科", sort_order=1, created_at=now, updated_at=now)
        ).inserted_primary_key[0]
        stage_id = db.execute(
            insert(m.stage).values(
                subject_id=subject_id,
                name="测试阶段",
                sort_order=1,
                is_enabled=1,
                created_at=now,
                updated_at=now,
            )
        ).inserted_primary_key[0]

        def add_q(qtype, prompt, options=None, ref=None):
            qid = db.execute(
                insert(m.question).values(
                    stage_id=stage_id,
                    question_type=qtype,
                    difficulty="easy",
                    prompt=prompt,
                    explanation="解析内容",
                    reference_answer=ref,
                    status="published",
                    last_published_fingerprint="fp-" + prompt,
                    created_at=now,
                    updated_at=now,
                )
            ).inserted_primary_key[0]
            for order, content, correct in options or []:
                db.execute(
                    insert(m.question_option).values(
                        question_id=qid,
                        option_order=order,
                        content=content,
                        is_correct=int(correct),
                    )
                )
            return qid

        single_id = add_q(
            "single",
            "单选题",
            [(1, "错项", False), (2, "对项", True)],
        )
        multi_id = add_q(
            "multiple",
            "多选题",
            [(1, "A", True), (2, "B", True), (3, "C", False)],
        )
        judge_id = add_q(
            "judgment",
            "判断题",
            [(1, "正确", True), (2, "错误", False)],
        )
        short_id = add_q("short_answer", "简答题", ref="参考答案要点")
        return subject_id, stage_id, [single_id, multi_id, judge_id, short_id]


def test_question_bank_and_full_practice_flow(api):  # noqa: F811
    client, engine = api
    subject_id, stage_id, (single_id, multi_id, judge_id, short_id) = seed_bank(engine)

    # Public question bank browsing
    subjects = client.get(PORTAL + "/question-bank/subjects").json()["data"]["items"]
    assert subjects[0]["question_count"] == 4
    stages = client.get(f"{PORTAL}/subjects/{subject_id}/stages").json()["data"]["items"]
    assert stages[0]["objective_count"] == 3 and stages[0]["short_answer_count"] == 1
    listing = client.get(f"{PORTAL}/stages/{stage_id}/questions").json()["data"]
    assert listing["total"] == 4
    assert "reference_answer" not in str(listing["items"])
    detail = client.get(f"{PORTAL}/questions/{short_id}").json()["data"]
    assert detail["reference_answer"] == "参考答案要点"

    # Register & login
    creds = dict(username="learner1", password=PASSWORD)
    post(client, REGISTER, 201, **creds)
    post(client, LOGIN, **creds)

    # Create sequential stage session
    created = client.post(
        PORTAL + "/practice-sessions",
        headers=HEADERS,
        json={"session_type": "stage", "stage_id": stage_id, "order_mode": "sequential"},
    )
    assert created.status_code == 201, created.text
    sid = created.json()["data"]["id"]

    # Concurrent active session rejected
    dup = client.post(
        PORTAL + "/practice-sessions",
        headers=HEADERS,
        json={"session_type": "random"},
    )
    assert dup.status_code == 409 and dup.json()["code"] == "ACTIVE_PRACTICE_EXISTS"

    # Answer single (wrong -> mistake record), multiple (correct), judgment (correct)
    def present(qid):
        res = client.post(
            f"{PORTAL}/practice-sessions/{sid}/items/{qid}/presentations",
            headers=HEADERS,
            json={},
        )
        assert res.status_code == 200, res.text
        return res.json()["data"]

    p_single = present(single_id)
    assert "is_correct" not in str(p_single["options"])
    r1 = client.post(
        f"{PORTAL}/practice-sessions/{sid}/items/{single_id}/answers",
        headers=HEADERS,
        json={"presentation_token": p_single["presentation_token"], "selected_orders": [1]},
    )
    assert r1.status_code == 200 and r1.json()["data"]["attempt"]["is_correct"] is False
    # Idempotent resubmission returns same result
    r1_dup = client.post(
        f"{PORTAL}/practice-sessions/{sid}/items/{single_id}/answers",
        headers=HEADERS,
        json={"presentation_token": p_single["presentation_token"], "selected_orders": [2]},
    )
    assert r1_dup.status_code == 200 and r1_dup.json()["data"]["attempt"]["is_correct"] is False

    # Revision conflict on multi
    p_multi = present(multi_id)
    with engine.begin() as db:
        db.execute(update(m.question).where(m.question.c.id == multi_id).values(answer_revision=2))
    stale = client.post(
        f"{PORTAL}/practice-sessions/{sid}/items/{multi_id}/answers",
        headers=HEADERS,
        json={"presentation_token": p_multi["presentation_token"], "selected_orders": [1, 2]},
    )
    assert stale.status_code == 409 and stale.json()["code"] == "QUESTION_CHANGED"
    p_multi = present(multi_id)
    r2 = client.post(
        f"{PORTAL}/practice-sessions/{sid}/items/{multi_id}/answers",
        headers=HEADERS,
        json={"presentation_token": p_multi["presentation_token"], "selected_orders": [1, 2]},
    )
    assert r2.status_code == 200 and r2.json()["data"]["attempt"]["is_correct"] is True

    p_judge = present(judge_id)
    r3 = client.post(
        f"{PORTAL}/practice-sessions/{sid}/items/{judge_id}/answers",
        headers=HEADERS,
        json={"presentation_token": p_judge["presentation_token"], "selected_orders": [1]},
    )
    assert r3.status_code == 200 and r3.json()["data"]["attempt"]["is_correct"] is True

    # Short answer: first simulate 503 failure (does not mark answered)
    p_short = present(short_id)
    client.app.state.short_answer_grader = FakeGrader(fail=True)
    failed = client.post(
        f"{PORTAL}/practice-sessions/{sid}/items/{short_id}/answers",
        headers=HEADERS,
        json={"presentation_token": p_short["presentation_token"], "submitted_answer": "我的回答"},
    )
    assert failed.status_code == 503

    # Retry short answer with passing score 7 -> session completes automatically
    grader = FakeGrader(score=7)
    client.app.state.short_answer_grader = grader
    r4 = client.post(
        f"{PORTAL}/practice-sessions/{sid}/items/{short_id}/answers",
        headers=HEADERS,
        json={"presentation_token": p_short["presentation_token"], "submitted_answer": "完整回答"},
    )
    assert r4.status_code == 200
    body = r4.json()["data"]
    assert body["attempt"]["ai_score"] == 7 and body["attempt"]["is_correct"] is True
    assert body["session"]["status"] == "completed" and grader.calls == 1

    # Statistics reflect all 4 answers (3 correct, 1 mistake)
    stats = client.get(PORTAL + "/me/statistics").json()["data"]
    assert stats["answered_count"] == 4
    assert stats["correct_count"] == 3
    assert stats["completed_practice_count"] == 1
    assert stats["today_answered_count"] == 4
    assert stats["mistake_count"] == 1

    # Unpublishing all pending questions auto-abandons an unanswered session
    random_s = client.post(
        PORTAL + "/practice-sessions",
        headers=HEADERS,
        json={"session_type": "random", "question_type": "single"},
    )
    assert random_s.status_code == 201
    rs_id = random_s.json()["data"]["id"]
    with engine.begin() as db:
        SubjectService.remove_pending_questions(db, [single_id])
        row = (
            db.execute(select(m.practice_session).where(m.practice_session.c.id == rs_id))
            .mappings()
            .one()
        )
        assert row["status"] == "abandoned" and row["question_count"] == 0

    # Mistake book: list, single-question retry, auto-mastery, logical remove & regression
    mistakes = client.get(PORTAL + "/mistakes").json()["data"]
    assert mistakes["total"] == 1 and mistakes["pending_reviewable_count"] == 1
    assert mistakes["items"][0]["question_id"] == single_id
    assert mistakes["items"][0]["level"] == "occasional"
    assert mistakes["items"][0]["available"] is True

    # Retry single mistake 3 consecutive times -> auto-mastered
    for expected_consecutive in (1, 2, 3):
        retry_res = client.post(
            PORTAL + "/practice-sessions",
            headers=HEADERS,
            json={"session_type": "mistake", "question_id": single_id},
        )
        assert retry_res.status_code == 201, retry_res.text
        retry_sid = retry_res.json()["data"]["id"]
        token = client.post(
            f"{PORTAL}/practice-sessions/{retry_sid}/items/{single_id}/presentations",
            headers=HEADERS,
            json={},
        ).json()["data"]["presentation_token"]
        ans = client.post(
            f"{PORTAL}/practice-sessions/{retry_sid}/items/{single_id}/answers",
            headers=HEADERS,
            json={"presentation_token": token, "selected_orders": [2]},
        )
        assert ans.status_code == 200 and ans.json()["data"]["attempt"]["is_correct"] is True
        m_row = client.get(PORTAL + "/mistakes").json()["data"]["items"][0]
        assert m_row["consecutive_correct"] == expected_consecutive

    assert (
        client.get(PORTAL + "/mistakes", params={"status": "mastered"}).json()["data"]["total"] == 1
    )
    assert client.get(PORTAL + "/mistakes").json()["data"]["pending_reviewable_count"] == 0

    # Logical remove hides mistake
    rm = client.delete(f"{PORTAL}/mistakes/{single_id}", headers=HEADERS)
    assert rm.status_code == 200
    assert client.get(PORTAL + "/mistakes").json()["data"]["total"] == 0

    # Answering wrong again restores removed mistake and resets consecutive_correct to 0
    again = client.post(
        PORTAL + "/practice-sessions",
        headers=HEADERS,
        json={"session_type": "stage", "stage_id": stage_id, "question_type": "single"},
    )
    again_sid = again.json()["data"]["id"]
    token2 = client.post(
        f"{PORTAL}/practice-sessions/{again_sid}/items/{single_id}/presentations",
        headers=HEADERS,
        json={},
    ).json()["data"]["presentation_token"]
    client.post(
        f"{PORTAL}/practice-sessions/{again_sid}/items/{single_id}/answers",
        headers=HEADERS,
        json={"presentation_token": token2, "selected_orders": [1]},
    )
    restored = client.get(PORTAL + "/mistakes").json()["data"]["items"][0]
    assert restored["error_count"] == 2 and restored["consecutive_correct"] == 0
    assert restored["level"] == "repeated"

    # Unpublished question remains visible with snapshot and available=False
    with engine.begin() as db:
        db.execute(
            update(m.question).where(m.question.c.id == single_id).values(status="unpublished")
        )
    unavail = client.get(PORTAL + "/mistakes").json()["data"]
    assert unavail["total"] == 1 and unavail["items"][0]["available"] is False
    assert unavail["pending_reviewable_count"] == 0
    blocked_retry = client.post(
        PORTAL + "/practice-sessions",
        headers=HEADERS,
        json={"session_type": "mistake", "question_id": single_id},
    )
    assert blocked_retry.status_code == 409 and blocked_retry.json()["code"] == "NO_QUESTIONS"
