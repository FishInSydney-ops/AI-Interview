import csv
import io
import secrets
from datetime import timedelta

from sqlalchemy import func, insert, or_, select, update

from app.common.errors import AppError
from app.common.responses import utc_iso
from app.infrastructure.models import student as students
from app.infrastructure.models import student_password_reset as resets
from app.infrastructure.models import student_session as sessions
from app.modules.admin_auth.security import PASSWORD_HASHER, utc_now
from app.modules.students.statistics import learning_statistics
from app.modules.system.service import SystemService, audit, require

MAX_EXPORT = 10_000


def student_query(keyword="", enabled=None):
    fields = students.c
    query = select(
        fields.id, fields.username, fields.nickname, fields.phone, fields.enabled, fields.created_at
    ).where(fields.deleted_at.is_(None))
    if keyword:
        query = query.where(
            or_(
                *[
                    col.icontains(keyword, autoescape=True)
                    for col in (fields.nickname, fields.username, fields.phone)
                ]
            )
        )
    if enabled is not None:
        query = query.where(fields.enabled == enabled)
    return query


def read_students(db, query, *, exporting=False):
    rows = db.execute(query.order_by(students.c.id.desc())).mappings().all()
    if exporting and len(rows) > MAX_EXPORT:
        raise AppError(400, "EXPORT_TOO_LARGE", "单次最多导出 10000 名学员，请缩小筛选范围")
    stats = learning_statistics(db, [row["id"] for row in rows])
    return [dict(row, enabled=bool(row["enabled"]), statistics=stats[row["id"]]) for row in rows]


def csv_text(value):
    value = value or ""
    if value.lstrip().startswith(("=", "+", "-", "@")) or value.startswith(("\t", "\r", "\n")):
        return "'" + value
    return value


def to_csv(rows):
    stream = io.StringIO(newline="")
    writer = csv.writer(stream)
    writer.writerow(
        [
            "ID",
            "用户名",
            "昵称",
            "手机号",
            "注册时间(UTC)",
            "学习天数",
            "已学课程",
            "刷题总数",
            "正确率",
            "累计面试次数",
            "状态",
        ]
    )
    for row in rows:
        stats = row["statistics"]
        writer.writerow(
            [
                row["id"],
                csv_text(row["username"]),
                csv_text(row["nickname"]),
                csv_text(row["phone"]),
                utc_iso(row["created_at"]),
                stats["learning_days"],
                stats["completed_courses"],
                stats["answered_count"],
                f"{stats['accuracy']:.1%}" if stats["accuracy"] is not None else "",
                stats["interview_count"],
                "已启用" if row["enabled"] else "已禁用",
            ]
        )
    return "\ufeff" + stream.getvalue()


def lock_students(db, ids):
    rows = db.execute(
        select(students.c.id, students.c.enabled)
        .where(students.c.id.in_(ids), students.c.deleted_at.is_(None))
        .order_by(students.c.id)
        .with_for_update()
    ).all()
    if len(rows) != len(ids):
        raise AppError(404, "NOT_FOUND", "学员不存在或已删除，请刷新后重试")
    return rows


def revoke_credentials(db, ids, now):
    db.execute(
        update(sessions)
        .where(sessions.c.student_id.in_(ids), sessions.c.revoked_at.is_(None))
        .values(revoked_at=now)
    )
    db.execute(
        update(resets)
        .where(
            resets.c.student_id.in_(ids),
            resets.c.consumed_at.is_(None),
            resets.c.revoked_at.is_(None),
        )
        .values(revoked_at=now)
    )


class StudentService(SystemService):
    def listing(self, keyword, enabled, page, page_size):
        query = student_query(keyword, enabled)
        with self.engine.connect() as db:
            total = db.scalar(select(func.count()).select_from(query.subquery()))
            items = read_students(db, query.offset((page - 1) * page_size).limit(page_size))
        return dict(items=items, total=total, page=page, page_size=page_size)

    def detail(self, student_id):
        last_login = (
            select(func.max(sessions.c.created_at))
            .where(sessions.c.student_id == student_id)
            .scalar_subquery()
        )
        query = (
            student_query()
            .where(students.c.id == student_id)
            .add_columns(students.c.email, last_login.label("last_login_at"))
        )
        with self.engine.connect() as db:
            rows = read_students(db, query)
        if not rows:
            raise AppError(404, "NOT_FOUND", "学员不存在或已删除")
        return rows[0]

    def batch(self, actor, context, ids, action):
        permission = "student:delete" if action == "delete" else "student:edit"
        with self.writing(actor, permission) as db:
            require(actor, "student:view")
            rows = lock_students(db, ids)
            enabled = int(action == "enable")
            changed = [r.id for r in rows if action == "delete" or r.enabled != enabled]
            if changed:
                now = utc_now()
                values = dict(enabled=enabled, updated_at=now)
                if action == "delete":
                    values["deleted_at"] = now
                db.execute(update(students).where(students.c.id.in_(changed)).values(**values))
                if not enabled:
                    revoke_credentials(db, changed, now)
                for key in changed:
                    audit(db, actor, "student." + action, f"学员:{key}", context)
        return {"changed_count": len(changed)}

    def export(self, actor, context, keyword, enabled):
        with self.writing(actor, "student:export") as db:
            require(actor, "student:view")
            rows = read_students(
                db, student_query(keyword, enabled).limit(MAX_EXPORT + 1), exporting=True
            )
            audit(db, actor, "student.export", f"学员CSV，共{len(rows)}条", context)
        return to_csv(rows)

    def temporary_password(self, actor, context, student_id):
        password = secrets.token_urlsafe(18)
        with self.writing(actor, "student:reset") as db:
            require(actor, "student:view")
            if not lock_students(db, [student_id])[0].enabled:
                raise AppError(409, "STUDENT_DISABLED", "已禁用的学员不能生成临时密码")
            now = utc_now()
            # The student row lock serializes generation, revocation and status changes.
            recent = db.scalar(
                select(func.count())
                .select_from(resets)
                .where(
                    resets.c.student_id == student_id,
                    resets.c.created_at > now - timedelta(minutes=5),
                )
            )
            if recent >= 5:
                raise AppError(429, "RATE_LIMITED", "生成过于频繁，请稍后再试")
            db.execute(
                update(resets)
                .where(
                    resets.c.student_id == student_id,
                    resets.c.consumed_at.is_(None),
                    resets.c.revoked_at.is_(None),
                )
                .values(revoked_at=now)
            )
            db.execute(
                update(sessions)
                .where(
                    sessions.c.student_id == student_id,
                    sessions.c.session_purpose == "password_reset",
                    sessions.c.revoked_at.is_(None),
                )
                .values(revoked_at=now)
            )
            db.execute(
                insert(resets).values(
                    student_id=student_id,
                    created_at=now,
                    temporary_password_hash=PASSWORD_HASHER.hash(password),
                )
            )
            audit(db, actor, "student.temporary_password", f"学员:{student_id}", context)
        return {"temporary_password": password}
