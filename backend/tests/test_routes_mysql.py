import os

import pytest
from sqlalchemy import insert, select, update
from test_admin_auth_mysql import CREDENTIALS, ORIGIN, api, resources  # noqa: F401

from app.infrastructure import models as m
from app.modules.admin_auth.security import utc_now

pytestmark = pytest.mark.skipif(not os.environ.get("MYSQL_TEST_DATABASE"), reason="需要独立数据库")
ADMIN = "/api/v1/admin"
ROUTES = ADMIN + "/routes"


def authenticate(client, engine, permissions=None):
    with engine.begin() as db:
        if permissions is None:
            db.execute(update(m.admin_user).values(is_super=1))
        else:
            now = utc_now()
            role_id = db.execute(
                insert(m.admin_role).values(
                    name="路线只读", code="route_read_test", created_at=now, updated_at=now
                )
            ).inserted_primary_key[0]
            for permission in permissions:
                db.execute(
                    insert(m.admin_role_permission).values(role_id=role_id, permission=permission)
                )
            db.execute(update(m.admin_user).values(role_id=role_id))
    assert (
        client.post(ADMIN + "/auth/sessions", json=CREDENTIALS, headers=ORIGIN).status_code == 200
    )


def seed(engine):
    with engine.begin() as db:
        now = utc_now()
        subject_ids = [
            db.execute(
                insert(m.subject).values(name=name, created_at=now, updated_at=now)
            ).inserted_primary_key[0]
            for name in ("路线测试归属学科", "路线测试补充学科")
        ]
        stage_ids = [
            db.execute(
                insert(m.stage).values(
                    name="课程阶段",
                    subject_id=subject_id,
                    is_enabled=0,
                    created_at=now,
                    updated_at=now,
                )
            ).inserted_primary_key[0]
            for subject_id in subject_ids
        ]
        course_ids = [
            db.execute(
                insert(m.course).values(
                    title=title,
                    course_url=f"https://www.bilibili.com/video/{slug}",
                    stage_id=stage_id,
                    status=status,
                    total_episodes=3,
                    duration_minutes=10,
                    created_at=now,
                    updated_at=now,
                )
            ).inserted_primary_key[0]
            for title, slug, stage_id, status in (
                ("未上架课", "route-draft", stage_ids[0], "unpublished"),
                ("跨科已上架课", "route-cross", stage_ids[1], "published"),
                ("关联到本学科的课", "route-linked", stage_ids[1], "published"),
            )
        ]
        db.execute(
            insert(m.course_subject_link).values(
                course_id=course_ids[2], subject_id=subject_ids[0], created_at=now
            )
        )
    return subject_ids[0], course_ids


def order(*course_ids):
    return [
        {"course_id": course_id, "sort_order": index}
        for index, course_id in enumerate(course_ids, 1)
    ]


def data(response, status=200):
    assert response.status_code == status, response.text
    return response.json()["data"]


def test_route_order_visibility_and_restore(api):  # noqa: F811
    client, engine = api
    authenticate(client, engine)
    subject_id, (draft, cross, linked) = seed(engine)
    assert data(client.get(ADMIN + "/route-options"))["subjects"]
    for scope, expected in (("subject", {draft, linked}), ("other", {cross})):
        response = client.get(
            ADMIN + "/route-course-options", params={"subject_id": subject_id, "scope": scope}
        )
        assert {row["course_id"] for row in data(response)["items"]} == expected
    created = data(
        client.post(
            ROUTES,
            headers=ORIGIN,
            json={"subject_id": subject_id, "name": "测试路线", "is_enabled": False},
        ),
        201,
    )
    url = f"{ROUTES}/{created['id']}"
    courses_url = url + "/courses"
    first = data(
        client.put(
            courses_url, headers=ORIGIN, json={"courses": list(reversed(order(draft, cross)))}
        )
    )
    assert [item["course_id"] for item in first["courses"]] == [draft, cross]
    assert first["courses"][1]["available"]
    assert first["courses"][0]["status"] == "unpublished"
    swapped = data(
        client.put(
            courses_url,
            headers=ORIGIN,
            json={"courses": order(cross, draft), "expected_updated_at": first["updated_at"]},
        )
    )
    assert [item["course_id"] for item in swapped["courses"]] == [cross, draft]
    assert (
        client.put(
            courses_url,
            headers=ORIGIN,
            json={"courses": [], "expected_updated_at": first["updated_at"]},
        ).json()["code"]
        == "VERSION_CONFLICT"
    )
    duplicate_position = [dict(course_id=course_id, sort_order=1) for course_id in (draft, cross)]
    for invalid in (order(draft, draft), duplicate_position, [dict(course_id=draft, sort_order=0)]):
        assert client.put(courses_url, headers=ORIGIN, json={"courses": invalid}).status_code == 400
    assert (
        client.put(courses_url, headers=ORIGIN, json={"courses": order(cross, 999999)}).json()[
            "code"
        ]
        == "INVALID_COURSE_REFERENCE"
    )
    assert data(client.get(courses_url)) == swapped

    course_url = f"{ADMIN}/courses/{cross}"
    data(client.delete(course_url, headers=ORIGIN))
    assert not data(client.get(courses_url))["courses"][0]["available"]
    data(client.put(courses_url, headers=ORIGIN, json={"courses": order(draft, cross)}))
    listed = data(client.get(ROUTES, params={"subject_id": subject_id, "is_enabled": False}))[
        "items"
    ][0]
    assert (listed["course_count"], listed["published_count"], listed["duration_minutes"]) == (
        2,
        0,
        10,
    )
    data(client.post(course_url + "/restorations", headers=ORIGIN, json={}))
    assert data(client.get(ROUTES))["items"][0]["published_count"] == 1
    data(client.patch(f"{ADMIN}/courses/{draft}", headers=ORIGIN, json={"status": "published"}))
    assert data(client.get(ROUTES))["items"][0]["published_count"] == 2
    assert client.patch(url, headers=ORIGIN, json={"subject_id": subject_id}).status_code == 400
    assert data(client.patch(url, headers=ORIGIN, json={"is_enabled": True}))["is_enabled"]
    data(client.delete(url, headers=ORIGIN))
    assert client.get(courses_url).status_code == 404
    assert (
        data(client.get(ROUTES, params={"deleted": True}))["items"][0]["deletion_batch_id"] is None
    )
    restored = data(client.post(url + "/restorations", headers=ORIGIN, json={}))
    assert restored["is_enabled"]
    assert [item["course_id"] for item in data(client.get(courses_url))["courses"]] == [
        draft,
        cross,
    ]

    data(client.delete(f"{ADMIN}/subjects/{subject_id}", headers=ORIGIN))
    assert data(client.get(ROUTES, params={"deleted": True}))["items"][0]["deletion_batch_id"]
    assert (
        client.post(url + "/restorations", headers=ORIGIN, json={}).json()["code"]
        == "RESTORE_CONFLICT"
    )
    data(client.post(f"{ADMIN}/subjects/{subject_id}/restorations", headers=ORIGIN, json={}))
    data(client.post(url + "/restorations", headers=ORIGIN, json={}))
    empty = data(client.put(courses_url, headers=ORIGIN, json={"courses": []}))
    assert empty["courses"] == []
    with engine.connect() as db:
        actions = set(db.execute(select(m.admin_operation_log.c.action)).scalars())
    assert {"route.create", "route.courses.replace", "route.delete", "route.restore"} <= actions


def test_read_only_route_permissions(api):  # noqa: F811
    client, engine = api
    assert client.get(ROUTES).status_code == 401
    authenticate(client, engine, ["route:view"])
    assert client.get(ROUTES).status_code == 200
    assert client.get(ADMIN + "/route-options").status_code == 200
    assert client.get(ADMIN + "/route-course-options?subject_id=1").status_code == 200
    assert (
        client.post(ROUTES, headers=ORIGIN, json={"subject_id": 1, "name": "拒绝"}).status_code
        == 403
    )
    assert client.patch(ROUTES + "/1", headers=ORIGIN, json={"is_enabled": True}).status_code == 403
    assert (
        client.put(ROUTES + "/1/courses", headers=ORIGIN, json={"courses": []}).status_code == 403
    )
    assert client.delete(ROUTES + "/1", headers=ORIGIN).status_code == 403


def test_route_preview_profile_is_persisted_and_can_be_cleared(api):  # noqa: F811
    client, engine = api
    authenticate(client, engine)
    now = utc_now()
    with engine.begin() as db:
        subject_id = db.execute(
            insert(m.subject).values(name="预览测试学科", created_at=now, updated_at=now)
        ).inserted_primary_key[0]
    payload = {
        "subject_id": subject_id,
        "name": "预览测试路线",
        "description": "既有路线描述",
        "target_audience": "  AI 初学者  ",
        "education_requirement": "本科及以上",
    }
    created = data(client.post(ROUTES, headers=ORIGIN, json=payload), 201)
    assert created["target_audience"] == "AI 初学者"
    assert created["education_requirement"] == "本科及以上"

    url = f"{ROUTES}/{created['id']}"
    assert (
        client.patch(url, headers=ORIGIN, json={"education_requirement": "长" * 256}).status_code
        == 400
    )
    data(
        client.patch(
            url,
            headers=ORIGIN,
            json={"target_audience": "   ", "expected_updated_at": created["updated_at"]},
        )
    )
    preview = data(client.get(ROUTES, params={"subject_id": subject_id}))["items"][0]
    assert preview["subject_name"] == "预览测试学科"
    assert preview["target_audience"] is None
    assert preview["education_requirement"] == "本科及以上"
    assert preview["description"] == "既有路线描述"
    assert preview["course_count"] == 0
