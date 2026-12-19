import math
import secrets
from datetime import datetime, timedelta

from sqlalchemy import delete, insert, select, update
from sqlalchemy.dialects.mysql import insert as mysql_insert
from sqlalchemy.engine import Engine
from sqlalchemy.exc import IntegrityError

from app.common.errors import AppError
from app.infrastructure.models import login_lock, rate_limit_counter, student
from app.infrastructure.models import student_password_reset as resets
from app.infrastructure.models import student_session as sessions
from app.modules.admin_auth.security import (
    DUMMY_HASH,
    PASSWORD_HASHER,
    SESSION_LIFETIME,
    token_digest,
    utc_now,
    verify_password,
)
from app.modules.students.service import revoke_credentials

RESET_LIFETIME = timedelta(minutes=15)
WINDOW = timedelta(minutes=5)


def rate_limit(engine, action, peer, account_key, *, ip_limit, account_limit):
    now = utc_now()
    start = now.replace(minute=now.minute // 5 * 5, second=0, microsecond=0)
    end = start + WINDOW
    # 在认证事务外提交计数，避免密码错误、注册冲突等导致频控回滚。
    with engine.begin() as db:
        for dimension, value, limit in (
            ("ip", peer, ip_limit),
            ("account", token_digest(account_key), account_limit),
        ):
            key = dict(
                action=action, dimension_type=dimension, dimension_key=value, window_start_at=start
            )
            counter = rate_limit_counter.c.request_count
            stmt = mysql_insert(rate_limit_counter).values(**key, expires_at=end, request_count=1)
            db.execute(stmt.on_duplicate_key_update(request_count=counter + 1))
            if db.scalar(select(counter).filter_by(**key)) > limit:
                break
        else:
            return
    raise AppError(
        429,
        "RATE_LIMITED",
        "操作过于频繁，请稍后再试",
        {"Retry-After": str(math.ceil((end - now).total_seconds()))},
    )


def lock_error(until, now):
    seconds = math.ceil((until - now).total_seconds())
    return AppError(
        429,
        "ACCOUNT_LOCKED",
        f"账号已锁定，请 {math.ceil(seconds / 60)} 分钟后重试",
        {"Retry-After": str(seconds)},
    )


def issue_session(db, student_id, reset_id=None):
    token = secrets.token_urlsafe(32)
    now = utc_now()
    purpose = "password_reset" if reset_id else "normal"
    expires = now + (RESET_LIFETIME if reset_id else SESSION_LIFETIME)
    db.execute(
        insert(sessions).values(
            student_id=student_id,
            session_token_hash=token_digest(token),
            session_purpose=purpose,
            password_reset_id=reset_id,
            created_at=now,
            expires_at=expires,
        )
    )
    return token, dict(purpose=purpose, expires_at=expires)


def revoke_session(db, token):
    if token:
        db.execute(
            update(sessions)
            .where(
                sessions.c.session_token_hash == token_digest(token),
                sessions.c.revoked_at.is_(None),
            )
            .values(revoked_at=utc_now())
        )


def lookup(db, token, *, writing=False, allow_reset=False):
    if not token or len(token) > 256:
        raise AppError(401, "AUTH_REQUIRED", "请先登录学员账号")
    query = select(sessions).where(
        sessions.c.session_token_hash == token_digest(token), sessions.c.revoked_at.is_(None)
    )
    session = db.execute(query).mappings().first()
    if not session:
        raise AppError(401, "AUTH_REQUIRED", "登录状态已失效，请重新登录")
    account_query = select(student).where(
        student.c.id == session["student_id"],
        student.c.deleted_at.is_(None),
        student.c.enabled == 1,
    )
    if writing:
        # 与管理端保持先学员、再会话的加锁顺序，等待期间会话可能已撤销。
        account_query = account_query.with_for_update()
    account = db.execute(account_query).mappings().first()
    if writing:
        session = db.execute(query.with_for_update()).mappings().first()
    if not account or not session:
        raise AppError(401, "AUTH_REQUIRED", "登录状态已失效，请重新登录")
    if session["expires_at"] <= utc_now():
        raise AppError(401, "SESSION_EXPIRED", "登录已过期，请重新登录")
    if not allow_reset and session["session_purpose"] != "normal":
        raise AppError(403, "PASSWORD_RESET_REQUIRED", "请先设置新密码")
    return account, session


def profile_data(account):
    return dict(
        id=account["id"],
        username=account["username"],
        nickname=account["nickname"],
        phone=account["phone"],
        email=account["email"],
        created_at=account["created_at"],
        avatar_path=None,
        onboarding_completed=account["onboarding_completed_at"] is not None,
    )


class StudentAuthService:
    def __init__(self, engine: Engine):
        self.engine = engine

    def register(self, username, password, peer):
        rate_limit(self.engine, "student_register", peer, username, ip_limit=10, account_limit=5)
        encoded = PASSWORD_HASHER.hash(password)
        now = utc_now()
        try:
            with self.engine.begin() as db:
                result = db.execute(
                    insert(student).values(
                        username=username,
                        password_hash=encoded,
                        created_at=now,
                        updated_at=now,
                        enabled=1,
                    )
                )
                return dict(id=result.inserted_primary_key[0], username=username)
        except IntegrityError as exc:
            if exc.orig.args[0] == 1062:
                raise AppError(409, "USERNAME_TAKEN", "用户名已被使用，请换一个") from None
            raise

    def login(self, username, password, old_token, peer):
        rate_limit(self.engine, "student_login", peer, username, ip_limit=30, account_limit=15)
        error = AppError(401, "INVALID_CREDENTIALS", "用户名或密码错误")
        with self.engine.begin() as db:
            account = (
                db.execute(
                    select(student)
                    .where(
                        student.c.username == username,
                        student.c.deleted_at.is_(None),
                        student.c.enabled == 1,
                    )
                    .with_for_update()
                )
                .mappings()
                .first()
            )
            if not account:
                verify_password(DUMMY_HASH, password)
                raise error
            student_id = account["id"]
            key = dict(account_domain="student", account_key=str(student_id))
            # 学员行已串行化同一账号的认证，未创建计数行时避免额外的间隙锁。
            lock = db.execute(select(login_lock).filter_by(**key)).mappings().first()
            now = utc_now()
            until = (
                datetime.fromisoformat(lock["locked_until"])
                if lock and lock["locked_until"]
                else None
            )
            if until and until > now:
                raise lock_error(until, now)
            valid = verify_password(account["password_hash"], password)
            reset_id = None
            if not valid:
                reset = (
                    db.execute(
                        select(resets)
                        .where(resets.c.student_id == student_id, resets.c.pending_guard == 1)
                        .with_for_update()
                    )
                    .mappings()
                    .first()
                )
                if reset and verify_password(reset["temporary_password_hash"], password):
                    reset_id = reset["id"]
                    db.execute(
                        update(resets).where(resets.c.id == reset_id).values(consumed_at=utc_now())
                    )
            if valid or reset_id:
                if lock:
                    db.execute(delete(login_lock).filter_by(**key))
                revoke_session(db, old_token)
                return issue_session(db, student_id, reset_id)
            failures = (lock["failed_count"] if lock and not until else 0) + 1
            now = utc_now()
            expiry = now + WINDOW if failures >= 5 else None
            values = dict(
                failed_count=failures,
                locked_until=expiry.isoformat() if expiry else None,
                updated_at=now,
            )
            if lock:
                db.execute(update(login_lock).filter_by(**key).values(**values))
            else:
                db.execute(insert(login_lock).values(**key, **values))
            if expiry:
                error = lock_error(expiry, now)
        # 失败次数、锁定时间必须提交后再返回错误。
        raise error

    def session(self, token):
        with self.engine.connect() as db:
            _, session = lookup(db, token, allow_reset=True)
            return dict(purpose=session["session_purpose"], expires_at=session["expires_at"])

    def logout(self, token):
        with self.engine.begin() as db:
            revoke_session(db, token)

    def profile(self, token, changes=None):
        with self.engine.begin() as db:
            account, _ = lookup(db, token, writing=changes is not None)
            if changes:
                db.execute(
                    update(student)
                    .where(student.c.id == account["id"])
                    .values(**changes, updated_at=utc_now())
                )
                account = {**account, **changes}
            return profile_data(account)

    def change_password(self, token, new_password, current_password, peer):
        with self.engine.connect() as db:
            actor, _ = lookup(db, token, allow_reset=True)
        rate_limit(
            self.engine, "student_password", peer, actor["username"], ip_limit=20, account_limit=5
        )
        with self.engine.begin() as db:
            account, session = lookup(db, token, writing=True, allow_reset=True)
            if session["session_purpose"] == "normal":
                if not current_password or not verify_password(
                    account["password_hash"], current_password
                ):
                    raise AppError(401, "INVALID_CREDENTIALS", "原密码错误")
            else:
                temporary_hash = db.scalar(
                    select(resets.c.temporary_password_hash).where(
                        resets.c.id == session["password_reset_id"],
                        resets.c.student_id == account["id"],
                    )
                )
                if temporary_hash and verify_password(temporary_hash, new_password):
                    raise AppError(400, "VALIDATION_ERROR", "新密码不能与临时密码相同")
            if verify_password(account["password_hash"], new_password):
                raise AppError(400, "VALIDATION_ERROR", "新密码不能与原密码相同")
            encoded = PASSWORD_HASHER.hash(new_password)
            now = utc_now()
            if session["expires_at"] <= now:
                raise AppError(401, "SESSION_EXPIRED", "登录已过期，请重新登录")
            db.execute(
                update(student)
                .where(student.c.id == account["id"])
                .values(password_hash=encoded, updated_at=now)
            )
            revoke_credentials(db, [account["id"]], now)
            db.execute(
                delete(login_lock).filter_by(
                    account_domain="student", account_key=str(account["id"])
                )
            )
            return issue_session(db, account["id"])
