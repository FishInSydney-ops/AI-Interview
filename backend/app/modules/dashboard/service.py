"""Admin dashboard aggregation service (read-only, no N+1 queries)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from sqlalchemy import and_, case, func, select

from app.infrastructure import models as m
from app.modules.admin_auth.security import utc_now

SHANGHAI_TZ = ZoneInfo("Asia/Shanghai")
ACTIVITY_LIMIT = 10

ADMIN_ACTION_LABELS: dict[str, str] = {
    "auth.login": "登录后台",
    "auth.login_failed": "登录失败",
    "auth.logout": "退出登录",
    "auth.password_change": "修改密码",
    "log.export": "导出日志",
    "file.upload": "上传图片",
    "settings.update": "更新设置",
}

ADMIN_ACTION_PREFIX_LABELS: tuple[tuple[str, str], ...] = (
    ("subject.create", "新增学科"),
    ("subject.update", "编辑学科"),
    ("subject.delete", "删除学科"),
    ("subject.restore", "恢复学科"),
    ("subject.reorder", "调整学科顺序"),
    ("subject.", "学科操作"),
    ("stage.create", "新增阶段"),
    ("stage.update", "编辑阶段"),
    ("stage.delete", "删除阶段"),
    ("stage.restore", "恢复阶段"),
    ("stage.reorder", "调整阶段顺序"),
    ("stage.", "阶段操作"),
    ("course.create", "新增课程"),
    ("course.save", "保存课程"),
    ("course.publish.batch", "批量上架课程"),
    ("course.publish", "上架课程"),
    ("course.update", "编辑课程"),
    ("course.delete", "删除课程"),
    ("course.restore", "恢复课程"),
    ("course.import", "导入课程"),
    ("course.", "课程操作"),
    ("question.create", "新增题目"),
    ("question.publish.batch", "批量上架题目"),
    ("question.publish", "上架题目"),
    ("question.update", "编辑题目"),
    ("question.delete", "删除题目"),
    ("question.restore", "恢复题目"),
    ("question.review", "审核题目"),
    ("question.import", "导入题目"),
    ("question.export", "导出题目"),
    ("question.", "题库操作"),
    ("kb.publish.batch", "批量上架面试题"),
    ("kb.publish", "上架面试题"),
    ("kb.import", "导入面试题"),
    ("kb.create", "新增面试题"),
    ("kb.update", "编辑面试题"),
    ("kb.delete", "删除面试题"),
    ("kb.restore", "恢复面试题"),
    ("kb.", "面试题操作"),
    ("interview.create", "新增面试题"),
    ("interview.update", "编辑面试题"),
    ("interview.delete", "删除面试题"),
    ("interview.restore", "恢复面试题"),
    ("interview.import", "导入面试题"),
    ("interview.", "面试题操作"),
    ("route.create", "新建路线"),
    ("route.courses.replace", "编排路线课程"),
    ("route.update", "编辑路线"),
    ("route.delete", "删除路线"),
    ("route.restore", "恢复路线"),
    ("route.", "路线操作"),
    ("student.enable", "启用学员"),
    ("student.disable", "禁用学员"),
    ("student.delete", "删除学员"),
    ("student.export", "导出学员"),
    ("student.reset", "重置学员密码"),
    ("student.", "学员操作"),
    ("user.create", "新增用户"),
    ("user.update", "编辑用户"),
    ("user.enable", "启用用户"),
    ("user.disable", "禁用用户"),
    ("user.delete", "删除用户"),
    ("user.reset", "重置用户密码"),
    ("user.", "用户操作"),
    ("role.create", "新增角色"),
    ("role.update", "编辑角色"),
    ("role.delete", "删除角色"),
    ("role.", "角色操作"),
    ("settings.", "系统设置"),
    ("file.", "文件操作"),
    ("log.", "日志操作"),
)


@dataclass(frozen=True)
class ShanghaiDayBounds:
    today_sh: date
    today_start_utc: datetime
    tomorrow_start_utc: datetime
    start_date_sh: date
    window_start_utc: datetime


def _shanghai_midnight_to_utc(day: date) -> datetime:
    local_midnight = datetime(day.year, day.month, day.day, tzinfo=SHANGHAI_TZ)
    return local_midnight.astimezone(timezone.utc).replace(tzinfo=None)


def shanghai_day_bounds(now_utc: datetime, days: int) -> ShanghaiDayBounds:
    """Convert naive/aware UTC timestamp to Shanghai natural day UTC bounds."""
    aware_utc = (
        now_utc.replace(tzinfo=timezone.utc)
        if now_utc.tzinfo is None
        else now_utc.astimezone(timezone.utc)
    )
    today_sh = aware_utc.astimezone(SHANGHAI_TZ).date()
    start_date_sh = today_sh - timedelta(days=days - 1)
    return ShanghaiDayBounds(
        today_sh=today_sh,
        today_start_utc=_shanghai_midnight_to_utc(today_sh),
        tomorrow_start_utc=_shanghai_midnight_to_utc(today_sh + timedelta(days=1)),
        start_date_sh=start_date_sh,
        window_start_utc=_shanghai_midnight_to_utc(start_date_sh),
    )


def truncate_text(text: str | None, max_length: int) -> str:
    cleaned = " ".join((text or "").split())
    if len(cleaned) <= max_length:
        return cleaned
    return cleaned[: max(0, max_length - 1)] + "…"


def format_admin_action(action: str) -> str:
    if action in ADMIN_ACTION_LABELS:
        return ADMIN_ACTION_LABELS[action]
    for prefix, label in ADMIN_ACTION_PREFIX_LABELS:
        if action.startswith(prefix):
            return label
    return action


def merge_recent_activities(items: list[dict], limit: int = ACTIVITY_LIMIT) -> list[dict]:
    return sorted(items, key=lambda item: (item["occurred_at"], item["id"]), reverse=True)[:limit]


def _display_name(nickname: str | None, username: str) -> str:
    cleaned = (nickname or "").strip()
    return cleaned or username


def _admin_action_tone(action: str, outcome: str) -> str:
    if outcome != "success":
        return "danger"
    if action.startswith("auth."):
        return "info"
    if any(token in action for token in ("delete", "disable")):
        return "warning"
    if any(token in action for token in ("create", "restore", "enable", "review")):
        return "success"
    return "primary"


def _card_totals(db, table, date_col, where_clause, bounds: ShanghaiDayBounds) -> dict:
    in_today = and_(date_col >= bounds.today_start_utc, date_col < bounds.tomorrow_start_utc)
    stmt = select(
        func.count().label("total"),
        func.coalesce(func.sum(case((in_today, 1), else_=0)), 0).label("today_added"),
    ).select_from(table)
    if where_clause is not None:
        stmt = stmt.where(where_clause)
    row = db.execute(stmt).mappings().one()
    return {"total": int(row["total"]), "today_added": int(row["today_added"])}


class DashboardService:
    def __init__(self, engine):
        self.engine = engine

    def overview(self, actor: dict, days: int = 7, now_utc: datetime | None = None) -> dict:
        bounds = shanghai_day_bounds(now_utc or utc_now(), days)
        can_view_logs = bool(actor.get("is_super") or "system:logs" in actor.get("permissions", []))

        with self.engine.connect() as db:
            cards = self._cards(db, bounds)
            user_growth = self._user_growth(db, bounds, days)
            question_distribution = self._question_distribution(db)
            student_activities = self._student_activities(db)
            admin_activities = self._admin_activities(db) if can_view_logs else []

        return {
            "cards": cards,
            "user_growth": user_growth,
            "question_distribution": question_distribution,
            "student_activities": student_activities,
            "admin_activities": admin_activities,
            "can_view_admin_logs": can_view_logs,
        }

    def _cards(self, db, bounds: ShanghaiDayBounds) -> dict:
        subjects = _card_totals(
            db, m.subject, m.subject.c.created_at, m.subject.c.deleted_at.is_(None), bounds
        )
        question_from = m.question.join(m.stage, m.stage.c.id == m.question.c.stage_id).join(
            m.subject, m.subject.c.id == m.stage.c.subject_id
        )
        questions = _card_totals(
            db,
            question_from,
            m.question.c.created_at,
            and_(
                m.question.c.deleted_at.is_(None),
                m.stage.c.deleted_at.is_(None),
                m.subject.c.deleted_at.is_(None),
            ),
            bounds,
        )
        students = _card_totals(
            db, m.student, m.student.c.created_at, m.student.c.deleted_at.is_(None), bounds
        )
        interviews = _card_totals(
            db, m.interview_session, m.interview_session.c.started_at, None, bounds
        )
        return {
            "subjects": subjects,
            "questions": questions,
            "students": students,
            "interviews": interviews,
        }

    def _user_growth(self, db, bounds: ShanghaiDayBounds, days: int) -> dict:
        day_expr = func.date(func.convert_tz(m.student.c.created_at, "+00:00", "+08:00"))
        stmt = (
            select(day_expr.label("day"), func.count().label("count"))
            .where(
                m.student.c.deleted_at.is_(None),
                m.student.c.created_at >= bounds.window_start_utc,
                m.student.c.created_at < bounds.tomorrow_start_utc,
            )
            .group_by(day_expr)
        )
        counts: dict[str, int] = {}
        for day_value, count in db.execute(stmt).all():
            key = day_value.isoformat() if hasattr(day_value, "isoformat") else str(day_value)
            counts[key] = int(count)

        series = []
        total_in_range = 0
        for offset in range(days):
            current_day = bounds.start_date_sh + timedelta(days=offset)
            day_str = current_day.isoformat()
            value = counts.get(day_str, 0)
            total_in_range += value
            series.append({"date": day_str, "count": value})

        return {
            "days": days,
            "total_in_range": total_in_range,
            "series": series,
        }

    def _question_distribution(self, db) -> list[dict]:
        s, t, q = m.subject.c, m.stage.c, m.question.c
        joined = m.subject.outerjoin(
            m.stage, and_(t.subject_id == s.id, t.deleted_at.is_(None))
        ).outerjoin(m.question, and_(q.stage_id == t.id, q.deleted_at.is_(None)))
        stmt = (
            select(
                s.id.label("subject_id"),
                s.name.label("subject_name"),
                s.theme_color,
                func.count(q.id).label("question_count"),
            )
            .select_from(joined)
            .where(s.deleted_at.is_(None))
            .group_by(s.id, s.name, s.theme_color, s.sort_order)
            .order_by(func.count(q.id).desc(), s.sort_order.asc(), s.id.asc())
        )
        return [
            {
                "subject_id": int(row["subject_id"]),
                "subject_name": row["subject_name"],
                "theme_color": row["theme_color"] or "#667eea",
                "question_count": int(row["question_count"]),
            }
            for row in db.execute(stmt).mappings().all()
        ]

    def _student_activities(self, db) -> list[dict]:
        items: list[dict] = []
        st = m.student.c

        # 1. AI 面试（完成或进行中）
        iv = m.interview_session.c
        iv_time = func.coalesce(iv.completed_at, iv.started_at)
        iv_stmt = (
            select(
                iv.id,
                iv.status,
                iv.subject_name_snapshot,
                iv.total_score,
                iv.started_at,
                iv.completed_at,
                st.username,
                st.nickname,
            )
            .select_from(m.interview_session.join(m.student, st.id == iv.student_id))
            .where(st.deleted_at.is_(None), iv.status.in_(("completed", "in_progress")))
            .order_by(iv_time.desc(), iv.id.desc())
            .limit(ACTIVITY_LIMIT)
        )
        for row in db.execute(iv_stmt).mappings().all():
            subject_name = row["subject_name_snapshot"]
            if row["status"] == "completed":
                score = row["total_score"]
                detail = (
                    f"{subject_name}面试，得分 {score} 分"
                    if score is not None
                    else f"完成 {subject_name} AI面试"
                )
                label, tone, at = "完成面试", "success", row["completed_at"] or row["started_at"]
            else:
                detail = f"开始 {subject_name} AI面试"
                label, tone, at = "发起面试", "info", row["started_at"]
            items.append(
                {
                    "id": f"interview-{row['id']}",
                    "actor_name": _display_name(row["nickname"], row["username"]),
                    "category": "interview",
                    "action_label": label,
                    "tone": tone,
                    "detail": detail,
                    "occurred_at": at,
                }
            )

        # 2. 新增错题
        mr, pa = m.mistake_record.c, m.practice_answer.c
        mr_stmt = (
            select(
                mr.id,
                mr.last_wrong_at,
                pa.prompt_snapshot,
                st.username,
                st.nickname,
            )
            .select_from(
                m.mistake_record.join(m.practice_answer, pa.id == mr.last_wrong_answer_id).join(
                    m.student, st.id == mr.student_id
                )
            )
            .where(st.deleted_at.is_(None))
            .order_by(mr.last_wrong_at.desc(), mr.id.desc())
            .limit(ACTIVITY_LIMIT)
        )
        for row in db.execute(mr_stmt).mappings().all():
            items.append(
                {
                    "id": f"mistake-{row['id']}",
                    "actor_name": _display_name(row["nickname"], row["username"]),
                    "category": "mistake",
                    "action_label": "新增错题",
                    "tone": "primary",
                    "detail": f"收录错题：{truncate_text(row['prompt_snapshot'], 36)}",
                    "occurred_at": row["last_wrong_at"],
                }
            )

        # 3. 课程分集学习
        ep, c = m.student_episode_completion.c, m.course.c
        ep_stmt = (
            select(
                ep.id,
                ep.episode_number,
                ep.completed_at,
                c.title,
                st.username,
                st.nickname,
            )
            .select_from(
                m.student_episode_completion.join(m.course, c.id == ep.course_id).join(
                    m.student, st.id == ep.student_id
                )
            )
            .where(st.deleted_at.is_(None), c.deleted_at.is_(None), ep.revoked_at.is_(None))
            .order_by(ep.completed_at.desc(), ep.id.desc())
            .limit(ACTIVITY_LIMIT)
        )
        for row in db.execute(ep_stmt).mappings().all():
            course_title = truncate_text(row["title"], 28)
            items.append(
                {
                    "id": f"course-{row['id']}",
                    "actor_name": _display_name(row["nickname"], row["username"]),
                    "category": "course",
                    "action_label": "学习课程",
                    "tone": "warning",
                    "detail": f"完成《{course_title}》第 {row['episode_number']} 集",
                    "occurred_at": row["completed_at"],
                }
            )

        # 4. 完成刷题练习
        ps, tg = m.practice_session.c, m.stage.c
        ps_stmt = (
            select(
                ps.id,
                ps.session_type,
                ps.question_count,
                ps.completed_at,
                tg.name.label("stage_name"),
                st.username,
                st.nickname,
            )
            .select_from(
                m.practice_session.outerjoin(
                    m.stage, and_(tg.id == ps.stage_id, tg.deleted_at.is_(None))
                ).join(m.student, st.id == ps.student_id)
            )
            .where(st.deleted_at.is_(None), ps.status == "completed")
            .order_by(ps.completed_at.desc(), ps.id.desc())
            .limit(ACTIVITY_LIMIT)
        )
        for row in db.execute(ps_stmt).mappings().all():
            count = row["question_count"]
            if row["session_type"] == "stage":
                stage_label = f"「{row['stage_name']}」" if row["stage_name"] else ""
                detail = f"完成{stage_label}阶段练习（{count} 题）"
            elif row["session_type"] == "mistake":
                detail = f"完成错题复习（{count} 题）"
            else:
                detail = f"完成随机练习（{count} 题）"
            items.append(
                {
                    "id": f"practice-{row['id']}",
                    "actor_name": _display_name(row["nickname"], row["username"]),
                    "category": "practice",
                    "action_label": "完成练习",
                    "tone": "warning",
                    "detail": detail,
                    "occurred_at": row["completed_at"],
                }
            )

        # 5. 新学员注册
        reg_stmt = (
            select(st.id, st.username, st.nickname, st.created_at)
            .where(st.deleted_at.is_(None))
            .order_by(st.created_at.desc(), st.id.desc())
            .limit(ACTIVITY_LIMIT)
        )
        for row in db.execute(reg_stmt).mappings().all():
            items.append(
                {
                    "id": f"register-{row['id']}",
                    "actor_name": _display_name(row["nickname"], row["username"]),
                    "category": "register",
                    "action_label": "注册账号",
                    "tone": "info",
                    "detail": "新学员注册账号",
                    "occurred_at": row["created_at"],
                }
            )

        return merge_recent_activities(items, ACTIVITY_LIMIT)

    def _admin_activities(self, db) -> list[dict]:
        lg = m.admin_operation_log.c
        stmt = (
            select(lg.id, lg.actor_name, lg.action, lg.target, lg.outcome, lg.created_at)
            .order_by(lg.created_at.desc(), lg.id.desc())
            .limit(ACTIVITY_LIMIT)
        )
        return [
            {
                "id": int(row["id"]),
                "actor_name": row["actor_name"],
                "action": row["action"],
                "action_label": format_admin_action(row["action"]),
                "tone": _admin_action_tone(row["action"], row["outcome"]),
                "target": row["target"],
                "outcome": row["outcome"],
                "occurred_at": row["created_at"],
            }
            for row in db.execute(stmt).mappings().all()
        ]
