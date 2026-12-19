import os
from pathlib import Path
from urllib.parse import quote

import pytest
from sqlalchemy import insert, select, update
from sqlalchemy.exc import OperationalError
from test_admin_auth_mysql import CREDENTIALS, ORIGIN, api, resources  # noqa: F401

from app.infrastructure import models as m
from app.modules.admin_auth.security import utc_now

pytestmark = pytest.mark.skipif(not os.environ.get("MYSQL_TEST_DATABASE"), reason="需要独立数据库")
ADMIN = "/api/v1/admin"
QUESTIONS = ADMIN + "/questions"
WORKBOOKS = Path(__file__).resolve().parents[2] / "文档数据"


def login(client, engine, *, super_admin=True):
    if super_admin:
        with engine.begin() as db:
            db.execute(update(m.admin_user).values(is_super=1))
    assert (
        client.post(ADMIN + "/auth/sessions", json=CREDENTIALS, headers=ORIGIN).status_code == 200
    )


def data(response, status=200):
    assert response.status_code == status, response.text
    return response.json()["data"]


def seed(engine, subject_name, stage_names):
    now = utc_now()
    with engine.begin() as db:
        subject_id = db.execute(
            insert(m.subject).values(name=subject_name, created_at=now, updated_at=now)
        ).inserted_primary_key[0]
        return [
            db.execute(
                insert(m.stage).values(
                    subject_id=subject_id, name=name, created_at=now, updated_at=now
                )
            ).inserted_primary_key[0]
            for name in stage_names
        ]


def test_import_supplied_workbooks_and_block_short_publication(api):  # noqa: F811
    client, engine = api
    login(client, engine)
    seed(engine, "AI应用与智能体开发", ["AI工程化-基础与项目实战", "AI应用全栈开发基础"])
    for filename, kind, count in [
        ("题库管理-测试数据(单选).xlsx", "single", 77),
        ("题库管理-测试数据(多选).xlsx", "multiple", 38),
        ("题库管理-测试数据(简答).xlsx", "short_answer", 198),
    ]:
        content = (WORKBOOKS / filename).read_bytes()
        headers = {**ORIGIN, "X-File-Name": quote(filename)}
        preview = data(
            client.post(ADMIN + "/question-import-previews", headers=headers, content=content)
        )
        assert len(preview["rows"]) == count and not preview["invalid_count"]
        assert all(row["question_type"] == kind for row in preview["rows"])
        assert data(client.get(QUESTIONS, params={"question_type": kind}))["total"] == 0
        token = {"preview_token": preview["preview_token"]}
        result = data(client.post(ADMIN + "/question-imports", headers=ORIGIN, json=token))
        assert result["created_count"] == preview["ready_count"] > 0
        assert (
            client.post(ADMIN + "/question-imports", headers=ORIGIN, json=token).status_code == 409
        )
        repeat = data(
            client.post(ADMIN + "/question-import-previews", headers=headers, content=content)
        )
        assert repeat["duplicate_count"] == count and repeat["preview_token"] is None
    short = data(client.get(QUESTIONS, params={"question_type": "short_answer"}))["items"][0]
    assert "reference_answer" not in short
    url = f"{QUESTIONS}/{short['id']}"
    detail = data(client.get(url))
    assert detail["reference_answer"] and detail["explanation"] and detail["tags"]
    assert detail["options"] == [] and detail["status"] == "draft"
    with pytest.raises(OperationalError) as blocked, engine.begin() as db:
        db.execute(
            update(m.question).where(m.question.c.id == short["id"]).values(reference_answer="   ")
        )
    assert blocked.value.orig.args[0] == 3819
    published_short = data(client.post(url + "/publications", headers=ORIGIN, json={}))
    assert published_short["status"] == "published"
    assert (
        client.patch(url, headers=ORIGIN, json={"reference_answer": "上架中修改"}).status_code
        == 409
    )
    data(client.delete(url + "/publication", headers=ORIGIN))
    edited = data(client.patch(url, headers=ORIGIN, json={"reference_answer": "人工校对后的答案"}))
    assert edited["answer_revision"] == detail["answer_revision"] + 1
    data(client.delete(url, headers=ORIGIN))
    restored = data(client.post(url + "/restorations", headers=ORIGIN, json={}))
    assert (
        restored["reference_answer"] == edited["reference_answer"]
        and restored["status"] == "unpublished"
    )
    with engine.connect() as db:
        assert (
            "question.import" in db.execute(select(m.admin_operation_log.c.action)).scalars().all()
        )


def test_objective_publication_and_revision(api):  # noqa: F811
    client, engine = api
    login(client, engine)
    (stage_id,) = seed(engine, "题目发布测试", ["首章"])
    payload = dict(
        stage_id=stage_id,
        prompt="请选择第一项",
        question_type="single",
        difficulty="easy",
        options=[
            dict(option_order=1, content="第一项", is_correct=True),
            dict(option_order=2, content="第二项", is_correct=False),
        ],
    )
    question = data(client.post(QUESTIONS, headers=ORIGIN, json=payload), 201)
    url = f"{QUESTIONS}/{question['id']}"
    assert (
        data(client.post(url + "/publications", headers=ORIGIN, json={}))["status"] == "published"
    )
    assert client.patch(url, headers=ORIGIN, json={"prompt": "新题干"}).status_code == 409
    assert data(client.delete(url + "/publication", headers=ORIGIN))["status"] == "unpublished"
    edited = data(client.patch(url, headers=ORIGIN, json={"prompt": "新题干"}))
    assert edited["answer_revision"] == question["answer_revision"] + 1
    assert (
        client.patch(
            url,
            headers=ORIGIN,
            json={"prompt": "旧提交", "expected_updated_at": question["updated_at"]},
        ).status_code
        == 409
    )


def test_question_permissions(api):  # noqa: F811
    client, engine = api
    assert client.get(QUESTIONS).status_code == 401
    login(client, engine, super_admin=False)
    assert client.get(QUESTIONS).status_code == 403
    assert client.post(ADMIN + "/question-import-previews", headers=ORIGIN).status_code == 403
