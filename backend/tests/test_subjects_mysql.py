import os

import pytest
from sqlalchemy import insert, select, update
from test_admin_auth_mysql import CREDENTIALS, ORIGIN, api, resources  # noqa: F401

from app.infrastructure import models as m
from app.modules.admin_auth.security import utc_now

pytestmark = pytest.mark.skipif(
    not os.environ.get("MYSQL_TEST_DATABASE"), reason="需要独立测试数据库"
)


def test_subject_stage_delete_restore_and_conflicts(api):  # noqa: F811
    c, engine = api
    with engine.begin() as db:
        db.execute(update(m.admin_user).values(is_super=1))
    assert (
        c.post("/api/v1/admin/auth/sessions", headers=ORIGIN, json=CREDENTIALS).status_code == 200
    )
    base = "/api/v1/admin/"

    def create(path, payload):
        r = c.post(base + path, headers=ORIGIN, json=payload)
        assert r.status_code == 201, r.text
        return r.json()["data"]

    subject = create("subjects", {"name": "Python", "icon": "🐍", "theme_color": "#abcdef"})
    sid = subject["id"]
    assert c.post(base + "subjects", headers=ORIGIN, json={"name": "Python"}).status_code == 409
    stage = create("stages", {"subject_id": sid, "name": "基础", "icon": "📖"})
    tid = stage["id"]
    assert (
        c.patch(base + f"stages/{tid}", headers=ORIGIN, json={"subject_id": 999}).status_code == 400
    )
    assert (
        c.patch(
            base + f"stages/{tid}",
            headers=ORIGIN,
            json={"name": "新名", "expected_updated_at": "2000-01-01T00:00:00Z"},
        ).status_code
        == 409
    )
    with engine.begin() as db:
        now = utc_now()
        cid = db.execute(
            insert(m.course).values(
                stage_id=tid,
                title="课程",
                course_url="https://example.test/python",
                total_episodes=2,
                status="published",
                created_at=now,
                updated_at=now,
            )
        ).inserted_primary_key[0]
    impact = c.get(base + f"subjects/{sid}/deletion-impact").json()["data"]
    assert impact["course_count"] == 1 and impact["stage_count"] == 1
    r = c.delete(base + f"subjects/{sid}", headers=ORIGIN)
    assert r.status_code == 200, r.text
    batch = r.json()["data"]["deletion_batch_id"]
    assert c.post(base + f"stages/{tid}/restorations", headers=ORIGIN, json={}).status_code == 409
    create("subjects", {"name": "Python"})
    restored = c.post(base + f"subjects/{sid}/restorations", headers=ORIGIN, json={})
    assert restored.json()["data"]["name"] == "Python（已恢复）"
    r = c.post(base + f"deletion-batches/{batch}/restorations", headers=ORIGIN, json={})
    assert r.status_code == 200, r.text
    with engine.connect() as db:
        assert db.execute(
            select(m.course.c.status, m.course.c.deleted_at).where(m.course.c.id == cid)
        ).one() == ("published", None)
    assert (
        c.patch(base + f"stages/{tid}", headers=ORIGIN, json={"is_enabled": False}).status_code
        == 200
    )
    with engine.connect() as db:
        assert (
            db.execute(select(m.course.c.deleted_at).where(m.course.c.id == cid)).scalar_one()
            is None
        )


def test_subject_permission_and_validation(api):  # noqa: F811
    c, _ = api
    assert c.get("/api/v1/admin/subjects").status_code == 401
    c.post("/api/v1/admin/auth/sessions", headers=ORIGIN, json=CREDENTIALS)
    assert c.post("/api/v1/admin/subjects", headers=ORIGIN, json={"name": "bad"}).status_code == 403


def test_stage_disable_preserves_answers_and_removes_pending(api):  # noqa: F811
    c, engine = api
    now = utc_now()
    with engine.begin() as db:
        db.execute(update(m.admin_user).values(is_super=1))
        sid = db.execute(
            insert(m.subject).values(name="练习关联", created_at=now, updated_at=now)
        ).inserted_primary_key[0]
        tid = db.execute(
            insert(m.stage).values(subject_id=sid, name="阶段", created_at=now, updated_at=now)
        ).inserted_primary_key[0]
        qid = db.execute(
            insert(m.question).values(
                stage_id=tid,
                question_type="single",
                difficulty="easy",
                prompt="test",
                status="draft",
                created_at=now,
                updated_at=now,
            )
        ).inserted_primary_key[0]
        session = db.execute(
            insert(m.practice_session).values(
                student_id=900,
                session_type="stage",
                stage_id=tid,
                status="in_progress",
                question_count=1,
                started_at=now,
            )
        ).inserted_primary_key[0]
        db.execute(
            insert(m.practice_session_item).values(
                session_id=session,
                question_id=qid,
                question_order=1,
                item_status="pending",
                created_at=now,
                updated_at=now,
            )
        )
    c.post("/api/v1/admin/auth/sessions", headers=ORIGIN, json=CREDENTIALS)
    r = c.patch(f"/api/v1/admin/stages/{tid}", headers=ORIGIN, json={"is_enabled": False})
    assert r.status_code == 200, r.text
    with engine.connect() as db:
        assert (
            db.execute(
                select(m.practice_session.c.status).where(m.practice_session.c.id == session)
            ).scalar_one()
            == "abandoned"
        )
        assert (
            db.execute(
                select(m.practice_session_item.c.item_status).where(
                    m.practice_session_item.c.session_id == session
                )
            ).scalar_one()
            == "removed"
        )
    c.patch(f"/api/v1/admin/stages/{tid}", headers=ORIGIN, json={"is_enabled": True})
    with engine.connect() as db:
        assert (
            db.execute(
                select(m.practice_session_item.c.item_status).where(
                    m.practice_session_item.c.session_id == session
                )
            ).scalar_one()
            == "removed"
        )


def test_stage_atomic_move_and_real_content_counts(api):  # noqa: F811
    c, engine = api
    with engine.begin() as db:
        db.execute(update(m.admin_user).values(is_super=1))
    c.post("/api/v1/admin/auth/sessions", headers=ORIGIN, json=CREDENTIALS)
    base = "/api/v1/admin/"
    sid = c.post(base + "subjects", headers=ORIGIN, json={"name": "排序与计数"}).json()["data"][
        "id"
    ]
    ids = [
        c.post(
            base + "stages", headers=ORIGIN, json={"subject_id": sid, "name": name, "sort_order": 0}
        ).json()["data"]["id"]
        for name in ["阶段一", "阶段二"]
    ]
    response = c.post(base + f"stages/{ids[1]}/position", headers=ORIGIN, json={"direction": "up"})
    assert response.status_code == 200, response.text
    rows = c.get(base + f"stages?subject_id={sid}").json()["data"]["items"]
    assert [r["id"] for r in rows] == list(reversed(ids))
    assert [r["sort_order"] for r in rows] == [1, 2]
    assert (
        c.post(
            base + f"stages/{ids[1]}/position", headers=ORIGIN, json={"direction": "up"}
        ).status_code
        == 409
    )
    with engine.begin() as db:
        now = utc_now()
        cid = db.execute(
            insert(m.course).values(
                stage_id=ids[0],
                title="计数课程",
                course_url="https://example.test/counts",
                total_episodes=1,
                status="unpublished",
                created_at=now,
                updated_at=now,
            )
        ).inserted_primary_key[0]
        db.execute(
            insert(m.course_subject_link).values(course_id=cid, subject_id=sid, created_at=now)
        )
        db.execute(
            insert(m.learning_route).values(
                subject_id=sid, name="路线", created_at=now, updated_at=now
            )
        )
        db.execute(
            insert(m.question).values(
                stage_id=ids[0],
                question_type="single",
                difficulty="easy",
                prompt="计数题",
                status="draft",
                created_at=now,
                updated_at=now,
            )
        )
    subject = c.get(base + "subjects?keyword=排序与计数").json()["data"]["items"][0]
    assert (subject["course_count"], subject["route_count"], subject["question_count"]) == (1, 1, 1)
    stages = c.get(base + f"stages?subject_id={sid}").json()["data"]["items"]
    assert sum(row["question_count"] for row in stages) == 1
