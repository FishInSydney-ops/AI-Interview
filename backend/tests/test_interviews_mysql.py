import os
from urllib.parse import quote

import pytest
from sqlalchemy import insert, select
from test_admin_auth_mysql import ORIGIN, api, resources  # noqa: F401
from test_interview_pdf import document
from test_questions_mysql import ADMIN, data, login

from app.infrastructure import models as m
from app.modules.admin_auth.security import utc_now

pytestmark = pytest.mark.skipif(not os.environ.get("MYSQL_TEST_DATABASE"), reason="需要独立数据库")
BASE = ADMIN + "/interview-questions"
PREVIEW = ADMIN + "/interview-import-previews"
CONFIRM = ADMIN + "/interview-imports"


def seed(engine, name):
    now = utc_now()
    with engine.begin() as db:
        return db.execute(
            insert(m.subject).values(name=name, created_at=now, updated_at=now)
        ).inserted_primary_key[0]


def test_correct_before_confirm_and_publish(api):  # noqa: F811
    client, engine = api
    login(client, engine)
    sid = seed(engine, "测试方向")
    headers = {**ORIGIN, "X-File-Name": quote("导入测试.pdf")}
    pdf = document(["1. 第一问？", "候选人：参考一"], ["2. 第二问？", "候选人：参考二"])

    def preview():
        return data(client.post(PREVIEW, headers=headers, params={"subject_id": sid}, content=pdf))

    result = preview()
    assert len(result["rows"]) == 2
    assert data(client.get(BASE))["total"] == 0
    payload = dict(
        preview_token=result["preview_token"],
        topic="数据库",
        difficulty="medium",
        tags=["索引", "索引"],
        rows=[dict(seq=2, prompt="校正的题干", reference_answer="MySQL")],
    )
    assert (
        client.post(
            CONFIRM, headers=ORIGIN, json=dict(payload, rows=[dict(seq=3, prompt="伪造")])
        ).status_code
        == 409
    )
    assert data(client.post(CONFIRM, headers=ORIGIN, json=payload))["created_count"] == 1
    assert client.post(CONFIRM, headers=ORIGIN, json=payload).status_code == 409
    retry = preview()
    assert [row["duplicate"] for row in retry["rows"]] == [False, True]
    assert (
        data(
            client.post(
                CONFIRM, headers=ORIGIN, json=dict(payload, preview_token=retry["preview_token"])
            )
        )["duplicate_count"]
        == 1
    )
    payload["rows"] = [dict(seq=1, prompt="第一问？")]
    assert data(client.post(CONFIRM, headers=ORIGIN, json=payload))["created_count"] == 1
    query = {"search": True, "keyword": "mysql"}
    assert data(client.get(BASE, params=query))["total"] == 0
    listing = data(client.get(BASE, params={"subject_id": sid, "keyword": "校正"}))
    assert listing["total"] == 1
    row = listing["items"][0]
    assert row["tags"] == ["索引"] and row["status"] == "draft"
    assert row["source_seq"] == row["source_page"] == 2 and row["source_file"] == "导入测试.pdf"
    assert "reference_answer" not in row
    url = BASE + f"/{row['id']}"
    assert data(client.get(url))["reference_answer"] == "MySQL"
    edit = dict(topic=None, difficulty="hard", expected_updated_at=row["updated_at"])
    for field in ("prompt", "reference_answer", "tags", "subject_id", "status"):
        assert client.patch(url, headers=ORIGIN, json={**edit, field: "不可改"}).status_code == 400
    assert data(client.patch(url, headers=ORIGIN, json=edit))["topic"] is None
    assert client.patch(url, headers=ORIGIN, json=edit).status_code == 409
    assert data(client.get(BASE, params={"unclassified": True}))["total"] == 1
    assert (
        data(client.post(url + "/publications", headers=ORIGIN, json={}))["status"] == "published"
    )
    assert data(client.get(BASE, params=query))["total"] == 1
    assert data(client.delete(url + "/publication", headers=ORIGIN))["status"] == "unpublished"
    assert data(client.get(BASE, params=query))["total"] == 0
    data(client.delete(url, headers=ORIGIN))
    assert client.get(url).status_code == 404
    with engine.connect() as db:
        assert "kb.import" in db.execute(select(m.admin_operation_log.c.action)).scalars().all()
        assert not db.execute(select(m.question)).first()


def test_manual_and_subject_visibility(api):  # noqa: F811
    client, engine = api
    login(client, engine)
    sid = seed(engine, "手工方向")
    body = dict(subject_id=sid, topic="自定义主题", prompt="题干", difficulty="medium")
    row = data(client.post(BASE, headers=ORIGIN, json=body), 201)
    assert row["reference_answer"] is None and row["source_file"] is None
    assert client.post(BASE, headers=ORIGIN, json=body).status_code == 409
    topics = data(client.get(ADMIN + "/interview-options", params={"subject_id": sid}))["topics"]
    assert any(t["count"] == 0 and t["configured"] for t in topics)
    assert dict(name="自定义主题", count=1, configured=False) in topics
    subject_url = ADMIN + f"/subjects/{sid}"
    assert data(client.get(subject_url + "/deletion-impact"))["interview_question_count"] == 1
    data(client.delete(subject_url, headers=ORIGIN))
    assert data(client.get(BASE, params={"subject_id": sid}))["total"] == 0
    assert client.get(BASE + f"/{row['id']}").status_code == 404
    assert client.post(BASE, headers=ORIGIN, json=body).status_code == 404


def test_forbidden(api):  # noqa: F811
    client, engine = api
    assert client.get(BASE).status_code == 401
    login(client, engine, super_admin=False)
    assert client.get(BASE).status_code == 403
    assert client.post(PREVIEW, params={"subject_id": 1}, headers=ORIGIN).status_code == 403
