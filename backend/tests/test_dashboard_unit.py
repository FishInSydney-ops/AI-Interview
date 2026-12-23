from datetime import date, datetime, timedelta
from types import SimpleNamespace

from fastapi.testclient import TestClient

from app.entry import main as main_module
from app.entry.config import Settings
from app.modules.dashboard.service import (
    ACTIVITY_LIMIT,
    DashboardService,
    format_admin_action,
    merge_recent_activities,
    shanghai_day_bounds,
    truncate_text,
)
from app.modules.system.router import actor as admin_actor


def test_shanghai_day_bounds_across_utc_midnight_boundary():
    # UTC 15:59:59 is Shanghai 23:59:59 on 2026-12-21
    before = shanghai_day_bounds(datetime(2026, 12, 21, 15, 59, 59), days=7)
    assert before.today_sh == date(2026, 12, 21)
    assert before.today_start_utc == datetime(2026, 12, 20, 16, 0, 0)
    assert before.tomorrow_start_utc == datetime(2026, 12, 21, 16, 0, 0)
    assert before.start_date_sh == date(2026, 12, 15)
    assert before.window_start_utc == datetime(2026, 12, 14, 16, 0, 0)

    # UTC 16:00:00 is Shanghai 00:00:00 on 2026-12-22
    after = shanghai_day_bounds(datetime(2026, 12, 21, 16, 0, 0), days=7)
    assert after.today_sh == date(2026, 12, 22)
    assert after.today_start_utc == datetime(2026, 12, 21, 16, 0, 0)
    assert after.tomorrow_start_utc == datetime(2026, 12, 22, 16, 0, 0)
    assert after.start_date_sh == date(2026, 12, 16)
    assert after.window_start_utc == datetime(2026, 12, 15, 16, 0, 0)


def test_shanghai_day_bounds_window_lengths():
    anchor = datetime(2026, 12, 21, 10, 0, 0)
    for days in (7, 30, 90):
        bounds = shanghai_day_bounds(anchor, days=days)
        span = (bounds.today_sh - bounds.start_date_sh).days + 1
        assert span == days
        assert bounds.tomorrow_start_utc - bounds.window_start_utc == timedelta(days=days)


def test_format_admin_action_mapping_and_fallback():
    assert format_admin_action("auth.login") == "登录后台"
    assert format_admin_action("auth.logout") == "退出登录"
    assert format_admin_action("subject.create") == "新增学科"
    assert format_admin_action("course.import_confirm") == "导入课程"
    assert format_admin_action("course.publish.batch") == "批量上架课程"
    assert format_admin_action("course.save") == "保存课程"
    assert format_admin_action("kb.publish.batch") == "批量上架面试题"
    assert format_admin_action("kb.import") == "导入面试题"
    assert format_admin_action("question.publish.batch") == "批量上架题目"
    assert format_admin_action("route.courses.replace") == "编排路线课程"
    assert format_admin_action("student.disable") == "禁用学员"
    assert format_admin_action("question.review") == "审核题目"
    assert format_admin_action("route.custom_op") == "路线操作"
    assert format_admin_action("custom.unknown_action") == "custom.unknown_action"


def test_truncate_text():
    assert truncate_text("短文本", 10) == "短文本"
    assert truncate_text("  多   空  格  ", 10) == "多 空 格"
    assert truncate_text("一二三四五六七八九十", 5) == "一二三四…"
    assert truncate_text(None, 5) == ""


def test_merge_recent_activities_orders_and_limits():
    base = datetime(2026, 12, 21, 12, 0, 0)
    items = [{"id": f"item-{i:02d}", "occurred_at": base + timedelta(minutes=i)} for i in range(15)]
    merged = merge_recent_activities(items, ACTIVITY_LIMIT)
    assert len(merged) == ACTIVITY_LIMIT
    assert merged[0]["id"] == "item-14"
    assert merged[-1]["id"] == "item-05"


def test_dashboard_route_days_query_validation(monkeypatch):
    seen_days: list[int] = []

    def fake_overview(self, actor, days=7, now_utc=None):
        seen_days.append(days)
        return {"days": days}

    monkeypatch.setattr(
        main_module,
        "Connections",
        lambda _settings: SimpleNamespace(engine=None, close=lambda: None),
    )
    monkeypatch.setattr(DashboardService, "overview", fake_overview)
    app = main_module.create_app(
        Settings(
            _env_file=None,
            mysql_password="test-only",
            minio_access_key="test-only",
            minio_secret_key="test-only",
        )
    )
    app.dependency_overrides[admin_actor] = lambda: {"is_super": 1, "permissions": []}

    with TestClient(app) as client:
        assert client.get("/api/v1/admin/dashboard").status_code == 200
        for value in (7, 30, 90):
            res = client.get("/api/v1/admin/dashboard", params={"days": value})
            assert res.status_code == 200, res.text
            assert res.json()["data"]["days"] == value

        for bad_value in (14, "abc"):
            res = client.get("/api/v1/admin/dashboard", params={"days": bad_value})
            assert res.status_code == 400, res.text
            assert res.json()["code"] == "VALIDATION_ERROR"

    assert seen_days == [7, 7, 30, 90]
