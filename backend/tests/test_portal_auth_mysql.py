import os
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta

import pytest
from sqlalchemy import select, update
from test_admin_auth_mysql import ORIGIN, api, resources  # noqa: F401
from test_students_mysql import login as admin_login

from app.common.errors import AppError
from app.infrastructure.models import login_lock, student, student_session
from app.modules.admin_auth.security import token_digest, utc_now, verify_password
from app.modules.portal.auth_service import StudentAuthService

pytestmark = pytest.mark.skipif(not os.environ.get("MYSQL_TEST_DATABASE"), reason="需要独立测试库")
ROOT = "/api/v1/portal"
ME = ROOT + "/me"
AUTH = ROOT + "/auth"
LOGIN = AUTH + "/sessions"
REGISTER = AUTH + "/registrations"
SESSION = AUTH + "/session"
CHANGE = AUTH + "/password"
COOKIE = "yszx_student_session"
HEADERS = {**ORIGIN, "Origin": "http://127.0.0.1:5173"}
PASSWORD = "TestOnly-2026"


def post(client, path, status=200, **fields):
    response = client.post(path, headers=HEADERS, json=fields)
    assert response.status_code == status, response.text
    return response.json()["data"]


def test_registration_profile_logout(api):  # noqa: F811
    client, engine = api
    credentials = dict(username="测试学员", password=PASSWORD)
    assert client.post(REGISTER, headers=ORIGIN, json=credentials).status_code == 403
    assert (
        client.post(REGISTER, headers={"Origin": HEADERS["Origin"]}, json=credentials).status_code
        == 403
    )
    for fields in (
        dict(username="a b"),
        dict(enabled=1),
        dict(password="short"),
        dict(password=" " * 8),
    ):
        post(client, REGISTER, 400, **(credentials | fields))
    created = post(client, REGISTER, 201, **credentials)
    assert COOKIE not in client.cookies and client.get(ME).status_code == 401
    post(client, REGISTER, 409, **credentials)
    response = client.post(LOGIN, headers=HEADERS, json=credentials)
    assert response.json()["data"]["purpose"] == "normal"
    token = client.cookies[COOKIE]
    assert token not in response.text
    assert all(
        x in response.headers["set-cookie"] for x in ("HttpOnly", "SameSite=strict", "Path=" + ROOT)
    )
    with engine.connect() as db:
        row = db.execute(
            select(student_session).where(student_session.c.student_id == created["id"])
        ).one()
        assert row.expires_at - row.created_at == timedelta(days=7)
        assert row.session_token_hash == token_digest(token)
        assert verify_password(
            db.scalar(select(student.c.password_hash).where(student.c.id == created["id"])),
            PASSWORD,
        )
    assert client.get("/api/v1/admin/auth/session").status_code == 401
    assert client.get(SESSION).json()["data"] == response.json()["data"]
    for payload in ({}, {"id": 2}, {"username": "abc"}, {"phone": "bad"}, {"email": "bad"}):
        assert client.patch(ME, headers=HEADERS, json=payload).status_code == 400
    info = dict(nickname="小云", phone="13800000000", email="test@example.test")
    assert client.patch(ME, headers=HEADERS, json=info).status_code == 200
    assert client.patch(ME, headers=HEADERS, json={"email": None}).status_code == 200
    profile = client.get(ME)
    assert "password" not in profile.text and "token" not in profile.text
    assert (info | created | {"email": None}).items() <= profile.json()["data"].items()
    assert client.delete(SESSION, headers=HEADERS).status_code == 200
    assert COOKIE not in client.cookies
    assert client.get(ME, headers={"Cookie": f"{COOKIE}={token}"}).status_code == 401


def test_lockout_and_rate_limit(api):  # noqa: F811
    client, engine = api
    name = "lock-test"
    post(client, REGISTER, 201, username=name, password=PASSWORD)
    for _ in range(4):
        post(client, LOGIN, 401, username=name, password="wrong")
    post(client, LOGIN, 429, username=name, password="wrong")
    response = client.post(LOGIN, headers=HEADERS, json=dict(username=name, password=PASSWORD))
    assert response.json()["code"] == "ACCOUNT_LOCKED"
    assert 0 < int(response.headers["Retry-After"]) <= 300
    with engine.begin() as db:
        db.execute(
            update(login_lock).values(locked_until=(utc_now() - timedelta(seconds=1)).isoformat())
        )
    post(client, LOGIN, username=name, password=PASSWORD)
    with engine.connect() as db:
        assert db.scalar(select(login_lock.c.id)) is None
    for _ in range(4):
        post(client, REGISTER, 409, username=name, password=PASSWORD)
    post(client, REGISTER, 429, username=name, password=PASSWORD)


def test_temporary_password_and_admin_status(api):  # noqa: F811
    client, engine = api
    name = "temp-test"
    admin_login(client, engine)
    key = post(client, REGISTER, 201, username=name, password=PASSWORD)["id"]
    service = StudentAuthService(engine)
    other, _ = service.login(name, PASSWORD, None, "other")
    url = f"/api/v1/admin/students/{key}/temporary-passwords"

    def generate():
        return client.post(url, headers=ORIGIN, json={}).json()["data"]["temporary_password"]

    temporary = generate()

    def attempt(i):
        try:
            return service.login(name, temporary, None, str(i))[0]
        except AppError as exc:
            assert exc.code == "INVALID_CREDENTIALS"

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(attempt, [1, 2]))
    assert results.count(None) == 1
    restricted = next(filter(None, results))
    with engine.connect() as db:
        row = db.execute(
            select(student_session).where(
                student_session.c.session_token_hash == token_digest(restricted)
            )
        ).one()
        assert row.expires_at - row.created_at == timedelta(minutes=15)
    assert service.profile(other)["username"] == name
    temporary = generate()
    with pytest.raises(AppError):
        service.session(restricted)
    assert post(client, LOGIN, username=name, password=temporary)["purpose"] == "password_reset"
    assert client.get(ME).json()["code"] == "PASSWORD_RESET_REQUIRED"
    assert client.patch(ME, headers=HEADERS, json={"nickname": "x"}).status_code == 403
    token = client.cookies[COOKIE]
    post(client, CHANGE, 400, new_password=temporary)
    post(client, CHANGE, new_password=PASSWORD + "2")
    assert client.cookies[COOKIE] != token
    assert client.get(ME).status_code == 200
    for previous in (other, token):
        with pytest.raises(AppError):
            service.session(previous)
    pending = generate()
    post(client, CHANGE, 401, current_password="incorrect", new_password=PASSWORD + "3")
    post(client, CHANGE, current_password=PASSWORD + "2", new_password=PASSWORD + "3")
    post(client, LOGIN, 401, username=name, password=pending)
    post(client, LOGIN, 401, username=name, password=PASSWORD + "2")
    post(client, LOGIN, username=name, password=PASSWORD + "3")
    for action in ("disable", "enable", "delete"):
        assert (
            client.post(
                "/api/v1/admin/student-batches", headers=ORIGIN, json=dict(ids=[key], action=action)
            ).status_code
            == 200
        )
        assert client.get(ME).status_code == 401
        post(
            client,
            LOGIN,
            200 if action == "enable" else 401,
            username=name,
            password=PASSWORD + "3",
        )
    post(client, REGISTER, 409, username=name, password=PASSWORD)


def test_isolated_sessions_rotation_and_expiry(api):  # noqa: F811
    client, engine = api
    account = dict(username="session-test", password=PASSWORD)
    post(client, REGISTER, 201, **account)
    service = StudentAuthService(engine)
    independent, _ = service.login(account["username"], PASSWORD, None, "independent")
    post(client, LOGIN, **account)
    old = client.cookies[COOKIE]
    post(client, LOGIN, **account)
    with pytest.raises(AppError):
        service.session(old)
    client.delete(SESSION, headers=HEADERS)
    assert service.session(independent)["purpose"] == "normal"
    post(client, LOGIN, **account)
    token = client.cookies[COOKIE]
    with engine.begin() as db:
        db.execute(
            update(student_session)
            .where(student_session.c.session_token_hash == token_digest(token))
            .values(expires_at=utc_now() - timedelta(seconds=1))
        )
    assert client.get(SESSION).json()["code"] == "SESSION_EXPIRED"
    assert client.get(ME).status_code == 401
    assert client.patch(ME, headers=HEADERS, json={"nickname": "expired"}).status_code == 401
    assert service.profile(independent)["nickname"] is None
