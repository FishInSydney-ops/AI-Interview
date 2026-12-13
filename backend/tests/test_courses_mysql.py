import io
import os
from urllib.parse import quote
from xml.sax.saxutils import escape
from zipfile import ZipFile

import pytest
from sqlalchemy import insert, select, update
from test_admin_auth_mysql import CREDENTIALS, ORIGIN, api, resources  # noqa: F401

from app.infrastructure import models as m
from app.modules.admin_auth.security import utc_now

pytestmark = pytest.mark.skipif(not os.environ.get("MYSQL_TEST_DATABASE"), reason="需要独立数据库")


def login(c, engine):
    with engine.begin() as db:
        db.execute(update(m.admin_user).values(is_super=1))
    assert (
        c.post("/api/v1/admin/auth/sessions", headers=ORIGIN, json=CREDENTIALS).status_code == 200
    )


def test_course_crud_parent_immutable_and_restore(api):  # noqa: F811
    c, engine = api
    login(c, engine)
    now = utc_now()
    with engine.begin() as db:
        sid = db.execute(
            insert(m.subject).values(name="课程管理验证", created_at=now, updated_at=now)
        ).inserted_primary_key[0]
        tid = db.execute(
            insert(m.stage).values(subject_id=sid, name="课程阶段", created_at=now, updated_at=now)
        ).inserted_primary_key[0]
    url = "/api/v1/admin/courses"
    data = dict(
        stage_id=tid,
        title="验证课程",
        course_url="https://www.bilibili.com/video/BVtestCrud",
        total_episodes=3,
        status="unpublished",
    )
    r = c.post(url, headers=ORIGIN, json=data)
    assert r.status_code == 201, r.text
    cid = r.json()["data"]["id"]
    assert c.get(url + "?keyword=验证课程").json()["data"]["total"] == 1
    assert c.post(url, headers=ORIGIN, json=data).status_code == 409
    assert c.patch(url + f"/{cid}", headers=ORIGIN, json={"stage_id": tid}).status_code == 400
    assert c.patch(url + f"/{cid}", headers=ORIGIN, json={"status": "published"}).status_code == 200
    assert c.delete(url + f"/{cid}", headers=ORIGIN).status_code == 200
    assert c.get(url + "?keyword=验证课程").json()["data"]["total"] == 0
    with engine.begin() as db:
        db.execute(update(m.stage).where(m.stage.c.id == tid).values(deleted_at=now))
    assert c.post(url + f"/{cid}/restorations", headers=ORIGIN, json={}).status_code == 409
    with engine.begin() as db:
        db.execute(update(m.stage).where(m.stage.c.id == tid).values(deleted_at=None))
    r = c.post(url + f"/{cid}/restorations", headers=ORIGIN, json={})
    assert r.status_code == 200 and r.json()["data"]["status"] == "published"


def workbook():
    headers = [
        "课程名称",
        "所属学科",
        "来源",
        "时长（分钟）",
        "BV号",
        "封面",
        "播放链接",
        "视频总集数",
    ]
    values = [
        "Excel课程",
        "精确学科名_机器人,第二学科",
        "B站",
        "20",
        "",
        "",
        "https://www.bilibili.com/video/BVtestImport",
        "4",
    ]
    rows = ""
    for index, items in enumerate([headers, values], 1):
        cells = "".join(
            f'<c r="{chr(65 + i)}{index}" t="inlineStr"><is><t>{escape(value)}</t></is></c>'
            for i, value in enumerate(items)
        )
        rows += f'<row r="{index}">{cells}</row>'
    out = io.BytesIO()
    with ZipFile(out, "w") as z:
        z.writestr(
            "xl/worksheets/sheet1.xml",
            '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><sheetData>'
            + rows
            + "</sheetData></worksheet>",
        )
    return out.getvalue()


def test_excel_preview_exact_names_confirmation_and_idempotence(api):  # noqa: F811
    c, engine = api
    login(c, engine)
    headers = {**ORIGIN, "X-File-Name": quote("B站-课程数据文件.xlsx")}
    url = "/api/v1/admin/course-import-previews"
    before = c.get("/api/v1/admin/courses").json()["data"]["total"]
    assert c.post(url, headers=ORIGIN, content=workbook()).status_code == 400
    r = c.post(url, headers=headers, content=workbook())
    assert r.status_code == 200, r.text
    data = r.json()["data"]
    assert data["ready_count"] == 1
    assert c.get("/api/v1/admin/courses").json()["data"]["total"] == before
    body = {"preview_token": data["preview_token"]}
    r = c.post("/api/v1/admin/course-imports", headers=ORIGIN, json=body)
    assert r.status_code == 200 and r.json()["data"]["created_count"] == 1, r.text
    assert c.post("/api/v1/admin/course-imports", headers=ORIGIN, json=body).status_code == 409
    with engine.connect() as db:
        names = set(db.execute(select(m.subject.c.name)).scalars())
        assert {"精确学科名_机器人", "第二学科"} <= names
    r = c.post(url, headers=headers, content=workbook()).json()["data"]
    assert r["duplicate_count"] == 1 and r["ready_count"] == 0


def test_course_permissions_and_invalid_excel(api):  # noqa: F811
    c, engine = api
    assert c.get("/api/v1/admin/courses").status_code == 401
    c.post("/api/v1/admin/auth/sessions", headers=ORIGIN, json=CREDENTIALS)
    assert c.get("/api/v1/admin/courses").status_code == 403
    assert (
        c.post(
            "/api/v1/admin/course-import-previews", headers=ORIGIN, content=workbook()
        ).status_code
        == 403
    )
    with engine.begin() as db:
        db.execute(update(m.admin_user).values(is_super=1))
    headers = {**ORIGIN, "X-File-Name": quote("B站-课程数据文件.xlsx")}
    response = c.post("/api/v1/admin/course-import-previews", headers=headers, content=b"not xlsx")
    assert response.status_code == 400 and response.json()["code"] == "INVALID_EXCEL"
