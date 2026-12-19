import os
from concurrent.futures import ThreadPoolExecutor

import pytest
from sqlalchemy import delete, insert, select, update
from test_admin_auth_mysql import ORIGIN, api, resources  # noqa: F401
from test_portal_auth_mysql import COOKIE, HEADERS, LOGIN, PASSWORD, REGISTER, post
from test_routes_mysql import ROUTES as ADMIN_ROUTES
from test_routes_mysql import authenticate, data, order, seed

from app.infrastructure import models as m
from app.modules.admin_auth.security import utc_now
from app.modules.students.statistics import learning_statistics

pytestmark = pytest.mark.skipif(not os.environ.get("MYSQL_TEST_DATABASE"), reason="需要独立数据库")
ROOT = "/api/v1/portal"
SUBJECTS = ROOT + "/subjects"
ROUTES = ROOT + "/routes"
COURSES = ROOT + "/courses"


@pytest.fixture
def catalog(api):  # noqa: F811
    client, engine = api
    with engine.begin() as db:
        for table in [
            m.student_episode_completion,
            m.route_course,
            m.learning_route,
            m.course_subject_link,
            m.course,
            m.stage,
            m.subject,
        ]:
            db.execute(delete(table))
    sid, (draft, cross, linked) = seed(engine)
    now = utc_now()
    with engine.begin() as db:
        db.execute(
            update(m.course)
            .where(m.course.c.id == cross)
            .values(description="导入来源：private.xlsx")
        )
        ids = []
        for i in range(3):
            key = db.execute(
                insert(m.learning_route).values(
                    subject_id=sid,
                    name=f"路线{i}",
                    is_enabled=int(i != 2),
                    created_at=now,
                    updated_at=now,
                )
            ).inserted_primary_key[0]
            ids.append(key)
            for index, course_id in enumerate([linked, draft, cross], 1):
                db.execute(
                    insert(m.route_course).values(
                        route_id=key, course_id=course_id, sort_order=index, created_at=now
                    )
                )
    return client, engine, sid, ids, draft, cross, linked


def login(client, name):
    fields = dict(username=name, password=PASSWORD)
    key = post(client, REGISTER, 201, **fields)["id"]
    post(client, LOGIN, **fields)
    return key


def test_visibility_and_order(catalog):
    client, engine, sid, ids, draft, cross, linked = catalog
    assert client.get(SUBJECTS + "?page_size=101").status_code == 400
    result = data(client.get(SUBJECTS + "?page_size=1"))
    assert result["total"] == 2 and result["items"][0]["course_count"] == 2
    assert result["items"][0]["route_count"] == 2
    listing = data(client.get(f"{SUBJECTS}/{sid}/routes"))
    assert [r["id"] for r in listing["items"]] == ids[:2]
    assert client.get(f"{ROUTES}/{ids[-1]}").status_code == 404
    url = f"{ROUTES}/{ids[0]}"
    response = client.get(url)
    items = data(response)["courses"]
    assert [c["id"] for c in items] == [linked, cross]
    assert "completed_count" not in response.text and "private.xlsx" not in response.text
    assert client.get(f"{COURSES}/{draft}").status_code == 404
    assert data(client.get(f"{COURSES}/{cross}"))["description"] is None
    with engine.begin() as db:
        db.execute(update(m.course).where(m.course.c.id == linked).values(status="unpublished"))
        db.execute(update(m.subject).where(m.subject.c.id != sid).values(deleted_at=utc_now()))
    assert data(client.get(url))["courses"] == []
    assert data(client.get(SUBJECTS))["items"][0]["course_count"] == 0
    with engine.begin() as db:
        db.execute(update(m.subject).where(m.subject.c.id == sid).values(deleted_at=utc_now()))
    assert client.get(url).status_code == 404
    assert client.get(f"{SUBJECTS}/{sid}/routes").status_code == 404


def test_progress_and_course_changes(catalog):
    client, engine, _, ids, draft, cross, _ = catalog
    url = f"{COURSES}/{cross}/episodes"

    def mark(number, flag=True):
        return client.put(f"{url}/{number}", headers=HEADERS, json={"completed": flag})

    assert client.get(url).status_code == 401 and mark(1).status_code == 401
    key = login(client, "route-progress")
    assert client.put(url + "/1", json={"completed": True}).status_code == 403
    for payload in ({"completed": 1}, {"completed": "true"}, {"completed": True, "student_id": 99}):
        assert client.put(url + "/1", headers=HEADERS, json=payload).status_code == 400
    assert mark(0).status_code == 400 and mark(4).status_code == 400
    assert client.get(f"{COURSES}/{draft}/episodes").status_code == 404
    assert data(mark(2, False))["completed_count"] == 0
    assert data(mark(1))["completed_numbers"] == [1]
    assert data(mark(1))["completed_numbers"] == [1]
    data(mark(3))
    assert data(mark(2))["is_completed"]
    for route_id in ids[:2]:
        assert data(client.get(f"{ROUTES}/{route_id}"))["courses"][1]["completed_count"] == 3

    def resize(total):
        with engine.begin() as db:
            db.execute(update(m.course).where(m.course.c.id == cross).values(total_episodes=total))
        return data(client.get(url))

    with engine.connect() as db:
        assert learning_statistics(db, [key])[key]["completed_courses"] == 1
    assert not resize(4)["is_completed"]
    assert resize(2)["completed_numbers"] == [1, 2]
    assert resize(3)["is_completed"]
    assert data(mark(2, False))["completed_numbers"] == [1, 3]
    assert not data(mark(2, False))["is_completed"]
    with engine.connect() as db:
        assert learning_statistics(db, [key])[key]["completed_courses"] == 0
    assert data(mark(2))["is_completed"]
    login(client, "other-learner")
    assert data(client.get(url))["completed_count"] == 0
    with engine.begin() as db:
        db.execute(update(m.course).where(m.course.c.id == cross).values(status="unpublished"))
    assert mark(1).status_code == 404 and client.get(url).status_code == 404


def test_concurrent_marks_and_reset_restriction(catalog):
    client, engine, _, _, _, cross, _ = catalog
    student_id = login(client, "concurrent-learner")
    url = f"{COURSES}/{cross}/episodes"

    def mark(number):
        return data(client.put(f"{url}/{number}", headers=HEADERS, json={"completed": True}))

    with ThreadPoolExecutor(max_workers=4) as pool:
        list(pool.map(mark, [1, 2, 1, 3]))
    assert data(client.get(url))["completed_numbers"] == [1, 2, 3]
    with engine.begin() as db:
        assert len(db.execute(select(m.student_episode_completion)).all()) == 3
        db.execute(
            update(m.student_session)
            .where(m.student_session.c.student_id == student_id)
            .values(session_purpose="password_reset", password_reset_id=123)
        )
    assert COOKIE in client.cookies
    assert client.get(url).status_code == 403
    assert client.put(url + "/2", headers=HEADERS, json={"completed": False}).status_code == 403


def test_admin_route_changes_reach_portal(catalog):
    client, engine, sid, _, draft, cross, linked = catalog
    authenticate(client, engine)
    target = next(row["id"] for row in data(client.get(SUBJECTS))["items"] if row["id"] != sid)

    def check(expected):
        cards = {row["id"]: row for row in data(client.get(SUBJECTS))["items"]}
        visible = data(client.get(f"{SUBJECTS}/{target}/routes"))
        admin = data(client.get(ADMIN_ROUTES, params={"subject_id": target, "is_enabled": True}))
        assert cards[target]["route_count"] == visible["total"] == admin["total"] == len(expected)
        assert [row["name"] for row in visible["items"]] == expected
        assert cards[sid]["route_count"] == 2

    check([])
    created = data(
        client.post(
            ADMIN_ROUTES,
            headers=ORIGIN,
            json={
                "name": "联动测试",
                "subject_id": target,
                "is_enabled": False,
            },
        ),
        201,
    )
    url = f"{ADMIN_ROUTES}/{created['id']}"
    check([])
    data(client.patch(url, headers=ORIGIN, json={"is_enabled": True}))
    check(["联动测试"])
    # 是否有课程及编排多少门课程都不影响路线数。
    data(
        client.put(url + "/courses", headers=ORIGIN, json={"courses": order(cross, draft, linked)})
    )
    check(["联动测试"])
    data(client.patch(url, headers=ORIGIN, json={"name": "新名称"}))
    check(["新名称"])
    data(client.patch(url, headers=ORIGIN, json={"is_enabled": False}))
    check([])
    data(client.patch(url, headers=ORIGIN, json={"is_enabled": True}))
    data(client.delete(url, headers=ORIGIN))
    check([])
    data(client.post(url + "/restorations", headers=ORIGIN, json={}))
    check(["新名称"])
