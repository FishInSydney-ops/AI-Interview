import os

import pytest
from sqlalchemy import insert, update
from test_admin_auth_mysql import api, resources  # noqa: F401

from app.infrastructure import models as m
from app.modules.admin_auth.security import utc_now

pytestmark = pytest.mark.skipif(not os.environ.get("MYSQL_TEST_DATABASE"), reason="需要独立数据库")
URL = "/api/v1/portal/home"


def test_public_home_visibility_and_order(api):  # noqa: F811
    client, engine = api
    now = utc_now()

    def read():
        response = client.get(URL)
        assert response.status_code == 200, response.text
        assert "private" not in response.text
        return response.json()["data"]

    assert read() == dict(
        subject_count=0, stage_count=0, question_count=0, interview_question_count=0, stages=[]
    )
    with engine.begin() as db:

        def add(table, **values):
            return db.execute(
                insert(table).values(created_at=now, updated_at=now, **values)
            ).inserted_primary_key[0]

        a = add(m.subject, name="方向A")
        b = add(m.subject, name="方向B")
        deleted = add(m.subject, name="private", deleted_at=now)
        first = add(m.stage, subject_id=a, name="入门")
        second = add(m.stage, subject_id=a, name="进阶")
        other = add(m.stage, subject_id=b, name="方向B入门")
        for i in range(10):
            add(m.stage, subject_id=a, name=f"阶段{i}")
        hidden = [
            add(m.stage, subject_id=a, name="private disabled", is_enabled=0),
            add(m.stage, subject_id=b, name="private removed", deleted_at=now),
            add(m.stage, subject_id=deleted, name="private subject"),
        ]
        values = dict(
            prompt="private",
            difficulty="easy",
            question_type="single",
            last_published_fingerprint="test",
        )
        for sid in hidden:
            add(m.question, **values, stage_id=sid, status="published")
        add(m.question, **values, stage_id=first, status="published", deleted_at=now)
        add(m.question, **values, stage_id=first, status="unpublished")
        for sid, status in [(deleted, "published"), (a, "draft"), (a, "published")]:
            add(
                m.interview_question,
                subject_id=sid,
                status=status,
                content_hash=f"{sid}{status}",
                difficulty="medium",
                prompt="private",
                reference_answer="private",
            )
        ids = [
            add(m.question, **values, stage_id=sid, status="draft")
            for sid in [first, second, second, other]
        ]
    result = read()
    assert result["subject_count"] == 2 and result["stage_count"] == 13
    assert result["interview_question_count"] == 1 and result["question_count"] == 0
    assert len(result["stages"]) == 8
    assert [row["id"] for row in result["stages"][:3]] == [first, other, second]
    with engine.begin() as db:
        db.execute(update(m.question).where(m.question.c.id.in_(ids)).values(status="published"))
    result = read()
    assert result["question_count"] == 4
    assert [(row["id"], row["question_count"]) for row in result["stages"]] == [
        (second, 2),
        (first, 1),
        (other, 1),
    ]
    with engine.begin() as db:
        db.execute(update(m.subject).where(m.subject.c.id == a).values(deleted_at=now))
    result = read()
    assert result["question_count"] == 1 and result["interview_question_count"] == 0
    assert [row["id"] for row in result["stages"]] == [other]
    assert client.post(URL).status_code == 405
