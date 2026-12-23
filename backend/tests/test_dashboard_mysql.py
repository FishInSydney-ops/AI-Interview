import os
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy import delete, insert, update
from test_admin_auth_mysql import CREDENTIALS, ORIGIN, api, resources  # noqa: F401

from app.infrastructure import models as m
from app.modules.admin_auth.security import utc_now

pytestmark = pytest.mark.skipif(not os.environ.get("MYSQL_TEST_DATABASE"), reason="需要独立数据库")
ROOT = "/api/v1/admin"
DASHBOARD = ROOT + "/dashboard"
SHANGHAI = ZoneInfo("Asia/Shanghai")


def shanghai_today_bounds_utc(now_utc: datetime) -> tuple[datetime, datetime]:
    today_sh = now_utc.replace(tzinfo=timezone.utc).astimezone(SHANGHAI).date()
    today_start = (
        datetime(today_sh.year, today_sh.month, today_sh.day, tzinfo=SHANGHAI)
        .astimezone(timezone.utc)
        .replace(tzinfo=None)
    )
    yesterday_mid = today_start - timedelta(hours=12)
    return today_start, yesterday_mid


def login(client, engine, permissions=None, role_code="test_dashboard_role"):
    now = utc_now()
    with engine.begin() as db:
        if permissions is None:
            db.execute(update(m.admin_user).values(is_super=1, role_id=None))
        else:
            rid = db.execute(
                insert(m.admin_role).values(
                    code=role_code, name="测试看板角色", created_at=now, updated_at=now
                )
            ).inserted_primary_key[0]
            if permissions:
                db.execute(
                    insert(m.admin_role_permission),
                    [dict(role_id=rid, permission=p) for p in permissions],
                )
            db.execute(update(m.admin_user).values(is_super=0, role_id=rid))
    assert client.post(ROOT + "/auth/sessions", json=CREDENTIALS, headers=ORIGIN).status_code == 200


def clean_business_tables(engine):
    with engine.begin() as db:
        for table in (
            m.admin_operation_log,
            m.admin_role_permission,
            m.admin_role,
            m.interview_session_item,
            m.interview_session,
            m.mistake_record,
            m.practice_answer,
            m.practice_session,
            m.student_episode_completion,
            m.course,
            m.question,
            m.stage,
            m.subject,
            m.student,
        ):
            db.execute(delete(table))


def get_data(response, status=200):
    assert response.status_code == status, response.text
    return response.json()["data"]


def test_dashboard_auth_and_validation(api):  # noqa: F811
    client, engine = api
    clean_business_tables(engine)

    # Unauthenticated -> 401
    assert client.get(DASHBOARD).status_code == 401

    # Authenticated without dashboard:view -> 403
    login(client, engine, permissions=["subject:view"], role_code="no_dashboard")
    assert client.get(DASHBOARD).status_code == 403

    # With dashboard:view but without system:logs -> admin_activities empty & flag false
    with engine.begin() as db:
        db.execute(
            insert(m.admin_operation_log).values(
                actor_id=None,
                actor_name="sys",
                action="auth.login",
                target="后台",
                ip="127.0.0.1",
                outcome="success",
                request_id="req-1",
                created_at=utc_now(),
            )
        )
    login(client, engine, permissions=["dashboard:view"], role_code="only_dashboard")
    res = get_data(client.get(DASHBOARD))
    assert res["can_view_admin_logs"] is False
    assert res["admin_activities"] == []

    # Invalid days -> 400
    bad = client.get(DASHBOARD, params={"days": 14})
    assert bad.status_code == 400
    assert bad.json()["code"] == "VALIDATION_ERROR"


def test_dashboard_counts_growth_distribution_and_activities(api):  # noqa: F811
    client, engine = api
    clean_business_tables(engine)
    now = utc_now()
    today_start, yesterday_mid = shanghai_today_bounds_utc(now)
    in_today = today_start + timedelta(minutes=5)
    before_today = today_start - timedelta(minutes=5)
    three_days_ago = yesterday_mid - timedelta(days=2)

    with engine.begin() as db:
        # Subjects: 2 active (1 created today), 1 deleted
        s1 = db.execute(
            insert(m.subject).values(
                name="AI大模型",
                theme_color="#667eea",
                sort_order=1,
                created_at=in_today,
                updated_at=in_today,
            )
        ).inserted_primary_key[0]
        s2 = db.execute(
            insert(m.subject).values(
                name="AI测试",
                theme_color="#43e97b",
                sort_order=2,
                created_at=before_today,
                updated_at=before_today,
            )
        ).inserted_primary_key[0]
        s_del = db.execute(
            insert(m.subject).values(
                name="已删学科",
                theme_color="#999999",
                sort_order=3,
                created_at=in_today,
                updated_at=in_today,
                deleted_at=in_today,
            )
        ).inserted_primary_key[0]

        # Stages: 1 active per active subject, 1 deleted under s1, 1 under deleted subject
        t1 = db.execute(
            insert(m.stage).values(
                subject_id=s1, name="基础阶段", sort_order=1, created_at=now, updated_at=now
            )
        ).inserted_primary_key[0]
        t2 = db.execute(
            insert(m.stage).values(
                subject_id=s2, name="测试基础", sort_order=1, created_at=now, updated_at=now
            )
        ).inserted_primary_key[0]
        t_del = db.execute(
            insert(m.stage).values(
                subject_id=s1,
                name="已删阶段",
                sort_order=2,
                created_at=now,
                updated_at=now,
                deleted_at=now,
            )
        ).inserted_primary_key[0]
        t_under_del_subj = db.execute(
            insert(m.stage).values(
                subject_id=s_del, name="挂死阶段", sort_order=1, created_at=now, updated_at=now
            )
        ).inserted_primary_key[0]

        # Questions: draft + published + unpublished count; deleted / orphan excluded
        def add_q(stage_id, status, created_at, deleted_at=None):
            return db.execute(
                insert(m.question).values(
                    stage_id=stage_id,
                    question_type="single",
                    difficulty="easy",
                    prompt=f"题-{stage_id}-{status}",
                    status=status,
                    last_published_fingerprint="fp" if status == "published" else None,
                    created_at=created_at,
                    updated_at=created_at,
                    deleted_at=deleted_at,
                )
            ).inserted_primary_key[0]

        q1 = add_q(t1, "draft", in_today)
        add_q(t1, "published", before_today)
        add_q(t1, "unpublished", before_today)
        add_q(t2, "draft", in_today)
        add_q(t1, "published", in_today, deleted_at=in_today)  # excluded (deleted question)
        add_q(t_del, "published", in_today)  # excluded (deleted stage)
        add_q(t_under_del_subj, "published", in_today)  # excluded (deleted subject)

        # Students: 3 active (1 today, 1 yesterday, 1 three days ago), 1 deleted
        u1 = db.execute(
            insert(m.student).values(
                username="stu_today",
                nickname="张三",
                password_hash="x",
                created_at=in_today,
                updated_at=in_today,
            )
        ).inserted_primary_key[0]
        u2 = db.execute(
            insert(m.student).values(
                username="stu_yday",
                nickname=None,
                password_hash="x",
                created_at=before_today,
                updated_at=before_today,
            )
        ).inserted_primary_key[0]
        db.execute(
            insert(m.student).values(
                username="stu_old",
                password_hash="x",
                created_at=three_days_ago,
                updated_at=three_days_ago,
            )
        )
        u_del = db.execute(
            insert(m.student).values(
                username="stu_deleted",
                password_hash="x",
                created_at=in_today,
                updated_at=in_today,
                deleted_at=in_today,
            )
        ).inserted_primary_key[0]

        # Interviews: 1 completed today, 1 in_progress today, 1 abandoned yesterday
        db.execute(
            insert(m.interview_session).values(
                student_id=u1,
                subject_id=s1,
                subject_name_snapshot="AI大模型",
                difficulty="medium",
                requested_count=5,
                question_count=5,
                phase="completed",
                status="completed",
                total_score=88,
                started_at=in_today,
                completed_at=in_today + timedelta(minutes=2),
                updated_at=in_today,
            )
        )
        db.execute(
            insert(m.interview_session).values(
                student_id=u2,
                subject_id=s2,
                subject_name_snapshot="AI测试",
                difficulty="easy",
                requested_count=3,
                question_count=3,
                phase="question",
                status="in_progress",
                started_at=in_today + timedelta(minutes=1),
                updated_at=in_today,
            )
        )
        db.execute(
            insert(m.interview_session).values(
                student_id=u2,
                subject_id=s1,
                subject_name_snapshot="AI大模型",
                difficulty="hard",
                requested_count=3,
                question_count=3,
                phase="intro",
                status="abandoned",
                started_at=before_today,
                updated_at=before_today,
            )
        )

        # Practice session + mistake record (for active student) + deleted student interview
        ps1 = db.execute(
            insert(m.practice_session).values(
                student_id=u1,
                session_type="stage",
                stage_id=t1,
                status="completed",
                question_count=5,
                started_at=in_today,
                completed_at=in_today + timedelta(minutes=3),
            )
        ).inserted_primary_key[0]
        pa1 = db.execute(
            insert(m.practice_answer).values(
                session_id=ps1,
                question_id=q1,
                question_type_snapshot="single",
                prompt_snapshot="什么是 Redis 持久化方式？",
                is_correct=0,
                answered_at=in_today + timedelta(minutes=3),
            )
        ).inserted_primary_key[0]
        db.execute(
            insert(m.mistake_record).values(
                student_id=u1,
                question_id=q1,
                last_wrong_answer_id=pa1,
                error_count=1,
                consecutive_correct=0,
                last_wrong_at=in_today + timedelta(minutes=4),
            )
        )
        # Deleted student's interview should NOT appear in student_activities
        db.execute(
            insert(m.interview_session).values(
                student_id=u_del,
                subject_id=s1,
                subject_name_snapshot="AI大模型",
                difficulty="easy",
                requested_count=3,
                question_count=3,
                phase="intro",
                status="in_progress",
                started_at=in_today + timedelta(minutes=10),
                updated_at=in_today,
            )
        )

        # Active & deleted courses + episode completions
        c_active = db.execute(
            insert(m.course).values(
                stage_id=t1,
                title="Agent 入门实战",
                course_url="https://example.test/c1",
                total_episodes=3,
                status="published",
                created_at=now,
                updated_at=now,
            )
        ).inserted_primary_key[0]
        c_deleted = db.execute(
            insert(m.course).values(
                stage_id=t1,
                title="已删除课程",
                course_url="https://example.test/c2",
                total_episodes=2,
                status="published",
                created_at=now,
                updated_at=now,
                deleted_at=now,
            )
        ).inserted_primary_key[0]
        db.execute(
            insert(m.student_episode_completion),
            [
                dict(
                    student_id=u1,
                    course_id=c_active,
                    episode_number=1,
                    completed_at=in_today + timedelta(minutes=5),
                ),
                dict(
                    student_id=u1,
                    course_id=c_deleted,
                    episode_number=1,
                    completed_at=in_today + timedelta(minutes=12),
                ),
            ],
        )

    login(client, engine, permissions=None)
    result = get_data(client.get(DASHBOARD, params={"days": 7}))

    # 1. Cards
    assert result["cards"] == {
        "subjects": {"total": 2, "today_added": 1},
        "questions": {"total": 4, "today_added": 2},
        "students": {"total": 3, "today_added": 1},
        "interviews": {"total": 4, "today_added": 3},
    }

    # 2. User growth 7 / 30 / 90 days
    assert result["user_growth"]["days"] == 7
    assert len(result["user_growth"]["series"]) == 7
    assert result["user_growth"]["total_in_range"] == 3
    for window in (30, 90):
        res_w = get_data(client.get(DASHBOARD, params={"days": window}))
        assert len(res_w["user_growth"]["series"]) == window
        assert res_w["user_growth"]["total_in_range"] == 3

    # 3. Question distribution matches cards.questions.total and sorts descending
    dist = result["question_distribution"]
    assert [(d["subject_name"], d["question_count"], d["theme_color"]) for d in dist] == [
        ("AI大模型", 3, "#667eea"),
        ("AI测试", 1, "#43e97b"),
    ]
    assert sum(d["question_count"] for d in dist) == result["cards"]["questions"]["total"]

    # 4. Student activities ordered desc, capped at 10, excluding deleted student & course
    activities = result["student_activities"]
    assert len(activities) <= 10
    assert all(a["actor_name"] != "stu_deleted" for a in activities)
    assert all("已删除课程" not in a["detail"] for a in activities)
    times = [a["occurred_at"] for a in activities]
    assert times == sorted(times, reverse=True)
    categories = {a["category"] for a in activities}
    assert {"interview", "mistake", "course", "practice", "register"} <= categories

    # 5. Super admin can view admin operation logs
    assert result["can_view_admin_logs"] is True
    assert len(result["admin_activities"]) >= 1
    assert result["admin_activities"][0]["action_label"] == "登录后台"
