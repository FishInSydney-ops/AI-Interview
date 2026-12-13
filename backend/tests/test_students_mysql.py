import csv
import io
import os
from datetime import datetime, timedelta

import pytest
from sqlalchemy import insert, select, update
from test_admin_auth_mysql import CREDENTIALS, ORIGIN, api, resources  # noqa: F401

from app.infrastructure import models as m
from app.modules.admin_auth.security import utc_now, verify_password

pytestmark = pytest.mark.skipif(not os.environ.get("MYSQL_TEST_DATABASE"), reason="需要独立数据库")
ROOT = "/api/v1/admin"
LIST = ROOT + "/students"
BATCH = ROOT + "/student-batches"
EXPORT = ROOT + "/student-exports"
NOW = datetime(2026, 11, 1, 15, 58)


def login(client, engine, permissions=None):
    with engine.begin() as db:
        if permissions is None:
            db.execute(update(m.admin_user).values(is_super=1))
        else:
            rid = db.execute(
                insert(m.admin_role).values(
                    code="test_student_view", name="测试学员角色", created_at=NOW, updated_at=NOW
                )
            ).inserted_primary_key[0]
            db.execute(
                insert(m.admin_role_permission),
                [dict(role_id=rid, permission=p) for p in permissions],
            )
            db.execute(update(m.admin_user).values(role_id=rid))
    assert client.post(ROOT + "/auth/sessions", json=CREDENTIALS, headers=ORIGIN).status_code == 200


def seed(engine, username, **fields):
    with engine.begin() as db:
        return db.execute(
            insert(m.student).values(
                username=username,
                password_hash="never-expose",
                created_at=NOW,
                updated_at=NOW,
                **fields,
            )
        ).inserted_primary_key[0]


def session(db, key):
    db.execute(
        insert(m.student_session).values(
            student_id=key,
            session_purpose="normal",
            session_token_hash=f"token-{key}",
            created_at=NOW,
            expires_at=utc_now() + timedelta(days=1),
        )
    )


def data(response, status=200):
    assert response.status_code == status, response.text
    return response.json()["data"]


def test_students_statistics_and_filters(api):  # noqa: F811
    client, engine = api
    login(client, engine)
    key = seed(
        engine, "learnOne", nickname="测试%学员", phone="001234567", email="test@example.test"
    )
    seed(engine, "learnTwo", nickname="测试学员", enabled=0)
    seed(engine, "learnDeleted", deleted_at=NOW)
    with engine.begin() as db:
        session(db, key)
        for n in range(4):
            completed = n < 3
            at = NOW + timedelta(minutes=n)
            sid = db.execute(
                insert(m.practice_session).values(
                    student_id=key,
                    session_type="mistake",
                    status="completed" if completed else "in_progress",
                    question_count=1 if completed else 2,
                    started_at=NOW,
                    completed_at=at if completed else None,
                )
            ).inserted_primary_key[0]
            db.execute(
                insert(m.practice_answer).values(
                    session_id=sid,
                    question_id=1,
                    question_type_snapshot="single",
                    prompt_snapshot="题干",
                    is_correct=int(n != 3),
                    answered_at=at,
                )
            )
        course_id = db.execute(
            insert(m.course).values(
                stage_id=1,
                title="测试课程",
                course_url="https://example.test/01",
                status="published",
                total_episodes=2,
                created_at=NOW,
                updated_at=NOW,
            )
        ).inserted_primary_key[0]
        db.execute(
            insert(m.student_episode_completion),
            [
                dict(student_id=key, course_id=course_id, episode_number=n, completed_at=NOW)
                for n in (1, 2, 3)
            ],
        )
    page = data(client.get(LIST, params={"keyword": "LEARN", "page_size": 1}))
    assert page["total"] == 2 and len(page["items"]) == 1
    assert page["items"][0]["statistics"]["accuracy"] is None
    for query in ({"keyword": "%", "enabled": 1}, {"keyword": "1234567"}, {"keyword": "learnone"}):
        (row,) = data(client.get(LIST, params=query))["items"]
        assert row["id"] == key and row["enabled"] is True and "email" not in row
    result = client.get(f"{LIST}/{key}")
    assert "password" not in result.text and "token-" not in result.text
    row = data(result)
    assert row["last_login_at"] == row["created_at"] and row["email"] == "test@example.test"
    assert row["statistics"] == dict(
        answered_count=4,
        correct_count=3,
        accuracy=0.75,
        completed_practice_count=3,
        learning_days=2,
        completed_courses=1,
        interview_count=None,
    )
    with engine.begin() as db:
        db.execute(
            update(m.student_episode_completion)
            .where(m.student_episode_completion.c.episode_number == 2)
            .values(revoked_at=NOW)
        )
    assert data(client.get(f"{LIST}/{key}"))["statistics"]["completed_courses"] == 0


def test_batch_rollback_and_credentials(api):  # noqa: F811
    client, engine = api
    login(client, engine)
    key = seed(engine, "batchOne")
    other = seed(engine, "batchTwo")
    with engine.begin() as db:
        session(db, key)
    url = f"{LIST}/{key}/temporary-passwords"
    first = client.post(url, headers=ORIGIN, json={})
    assert first.headers["cache-control"] == "no-store"
    pw1 = data(first, 201)["temporary_password"]
    pw2 = data(client.post(url, headers=ORIGIN, json={}), 201)["temporary_password"]
    assert pw1 != pw2

    def batch(action, ids):
        return client.post(BATCH, headers=ORIGIN, json=dict(action=action, ids=ids))

    for ids in ([], [key, key], [0], ["1"], list(range(1, 102))):
        assert batch("disable", ids).status_code == 400
    assert batch("disable", [key, 9999999]).status_code == 404
    assert data(client.get(f"{LIST}/{key}"))["enabled"]
    with engine.connect() as db:
        active = db.execute(
            select(m.student_password_reset.c.temporary_password_hash).where(
                m.student_password_reset.c.revoked_at.is_(None)
            )
        ).scalar_one()
        assert verify_password(active, pw2) and not verify_password(active, pw1)
    assert data(batch("disable", [key, other]))["changed_count"] == 2
    assert client.post(url, headers=ORIGIN, json={}).status_code == 409
    assert data(batch("enable", [key]))["changed_count"] == 1
    assert data(batch("delete", [key, other]))["changed_count"] == 2
    assert client.get(f"{LIST}/{key}").status_code == 404
    assert data(client.get(LIST, params={"keyword": "batch"}))["total"] == 0
    with engine.connect() as db:
        assert db.scalar(
            select(m.student_session.c.revoked_at).where(m.student_session.c.student_id == key)
        )
        assert not db.scalar(
            select(m.student_password_reset.c.id).where(
                m.student_password_reset.c.revoked_at.is_(None)
            )
        )
        assert (
            db.scalar(select(m.student.c.password_hash).where(m.student.c.id == key))
            == "never-expose"
        )
        logs = str(db.execute(select(m.admin_operation_log)).all())
        assert "student.delete" in logs and pw1 not in logs and pw2 not in logs


def test_export_and_roles(api):  # noqa: F811
    client, engine = api
    key = seed(engine, "csvOne", nickname="=sum(1,2)")
    seed(engine, "csvTwo", enabled=0)
    assert client.get(LIST).status_code == 401
    login(client, engine, ["student:view"])
    assert client.get(LIST).status_code == 200
    for action in ("disable", "delete"):
        assert (
            client.post(BATCH, headers=ORIGIN, json=dict(ids=[key], action=action)).status_code
            == 403
        )
    assert (
        client.post(f"{LIST}/{key}/temporary-passwords", headers=ORIGIN, json={}).status_code == 403
    )
    assert client.post(EXPORT, headers=ORIGIN, json={}).status_code == 403
    with engine.begin() as db:
        db.execute(update(m.admin_user).values(is_super=1))
    result = client.post(EXPORT, headers=ORIGIN, json={"keyword": "csv", "enabled": 1})
    assert result.status_code == 200 and result.headers["content-type"].startswith("text/csv")
    rows = list(csv.reader(io.StringIO(result.content.decode("utf-8-sig"))))
    assert len(rows) == 2 and rows[1][2] == "'=sum(1,2)" and "never-expose" not in result.text
    assert client.post(EXPORT, json={}).status_code == 403


def test_student_pending_migration_message(api):  # noqa: F811
    client, engine = api
    login(client, engine)
    with engine.begin() as db:
        db.exec_driver_sql("ALTER TABLE student RENAME COLUMN phone TO pending_phone")
    try:
        result = client.get(LIST)
        assert result.status_code == 503
        assert result.json()["code"] == "STUDENT_SCHEMA_PENDING"
        assert "0007" in result.json()["message"] and "SELECT" not in result.text
    finally:
        with engine.begin() as db:
            db.exec_driver_sql("ALTER TABLE student RENAME COLUMN pending_phone TO phone")


def test_student_sensitive_permissions_and_password_limit(api):  # noqa: F811
    client, engine = api
    login(client, engine)
    with engine.begin() as db:
        db.execute(
            insert(m.admin_role).values(
                code="super_admin", name="超级管理员", built_in=1, created_at=NOW, updated_at=NOW
            )
        )
    roles = data(client.get(ROOT + "/system/roles"))
    super_role = next(r for r in roles if r["code"] == "super_admin")
    assert {"student:reset", "student:export"} <= set(super_role["permissions"])

    key = seed(engine, "rateLimit")
    url = f"{LIST}/{key}/temporary-passwords"
    assert client.post(url, headers=ORIGIN, json={}).status_code == 201
    with engine.begin() as db:
        reset_id = db.scalar(
            select(m.student_password_reset.c.id).where(
                m.student_password_reset.c.student_id == key
            )
        )
        db.execute(
            update(m.student_password_reset)
            .where(m.student_password_reset.c.id == reset_id)
            .values(consumed_at=utc_now())
        )
        session(db, key)
        db.execute(
            insert(m.student_session).values(
                student_id=key,
                session_purpose="password_reset",
                password_reset_id=reset_id,
                session_token_hash="reset-only",
                created_at=utc_now(),
                expires_at=utc_now() + timedelta(minutes=15),
            )
        )
    for _ in range(4):
        assert client.post(url, headers=ORIGIN, json={}).status_code == 201
    assert client.post(url, headers=ORIGIN, json={}).status_code == 429
    with engine.connect() as db:
        active = db.scalars(
            select(m.student_session.c.session_purpose).where(
                m.student_session.c.student_id == key, m.student_session.c.revoked_at.is_(None)
            )
        ).all()
        assert active == ["normal"]
