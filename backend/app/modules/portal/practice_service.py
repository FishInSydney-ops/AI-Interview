"""Student question bank, practice sessions, objective grading, and LLM short-answer grading."""

import base64
import hashlib
import hmac
import json
import random
import time

from sqlalchemy import and_, case, func, insert, select, update
from sqlalchemy.exc import IntegrityError

from app.common.errors import AppError
from app.infrastructure import models as m
from app.modules.admin_auth.security import utc_now
from app.modules.routes.service import pagination
from app.modules.students.statistics import learning_statistics

s = m.subject.c
t = m.stage.c
q = m.question.c
qo = m.question_option.c
ps = m.practice_session.c
psi = m.practice_session_item.c
pa = m.practice_answer.c
pao = m.practice_answer_option.c
mr = m.mistake_record.c
c = m.course.c
sec = m.student_episode_completion.c

active_stage_join = m.stage.join(m.subject, s.id == t.subject_id)
active_stage_where = and_(t.deleted_at.is_(None), t.is_enabled == 1, s.deleted_at.is_(None))
available_question_from = m.question.join(m.stage, t.id == q.stage_id).join(
    m.subject, s.id == t.subject_id
)
available_question_where = and_(
    q.status == "published",
    q.deleted_at.is_(None),
    t.deleted_at.is_(None),
    t.is_enabled == 1,
    s.deleted_at.is_(None),
)


def derive_token_secret(settings) -> bytes:
    configured = settings.presentation_token_secret.get_secret_value().strip()
    if configured:
        return configured.encode("utf-8")
    return hmac.new(
        settings.mysql_password.get_secret_value().encode("utf-8"),
        b"yszx-presentation-token-v1",
        hashlib.sha256,
    ).digest()


class PresentationSigner:
    """Stateless HMAC-SHA256 token binding student, session, question, and answer revision."""

    def __init__(self, secret: bytes, ttl_seconds: int = 3600):
        self.secret = secret
        self.ttl_seconds = ttl_seconds

    def issue(self, *, student_id: int, session_id: int, question_id: int, revision: int) -> str:
        payload = {
            "uid": student_id,
            "sid": session_id,
            "qid": question_id,
            "rev": revision,
            "exp": int(time.time()) + self.ttl_seconds,
        }
        encoded = base64.urlsafe_b64encode(
            json.dumps(payload, separators=(",", ":")).encode("utf-8")
        ).rstrip(b"=")
        signature = hmac.new(self.secret, encoded, hashlib.sha256).digest()
        sig_encoded = base64.urlsafe_b64encode(signature).rstrip(b"=")
        return f"{encoded.decode('ascii')}.{sig_encoded.decode('ascii')}"

    def verify(self, token: str, *, student_id: int, session_id: int, question_id: int) -> int:
        try:
            body_part, sig_part = token.split(".", 1)
            expected = base64.urlsafe_b64encode(
                hmac.new(self.secret, body_part.encode("ascii"), hashlib.sha256).digest()
            ).rstrip(b"=")
            if not hmac.compare_digest(expected, sig_part.encode("ascii")):
                raise ValueError("signature mismatch")
            padding = "=" * (-len(body_part) % 4)
            payload = json.loads(base64.urlsafe_b64decode(body_part + padding).decode("utf-8"))
        except Exception as exc:
            raise AppError(400, "VALIDATION_ERROR", "题目令牌无效，请刷新题目后重试") from exc

        if (
            payload.get("uid") != student_id
            or payload.get("sid") != session_id
            or payload.get("qid") != question_id
            or not isinstance(payload.get("rev"), int)
            or not isinstance(payload.get("exp"), int)
        ):
            raise AppError(400, "VALIDATION_ERROR", "题目令牌与当前练习不匹配")
        if payload["exp"] < int(time.time()):
            raise AppError(409, "QUESTION_CHANGED", "题目展示已过期，请刷新后重新作答")
        return payload["rev"]


def grade_objective(
    question_type: str, options: list[dict], selected_orders: list[int] | None
) -> tuple[bool, set[int]]:
    if question_type not in {"single", "multiple", "judgment"}:
        raise AppError(400, "VALIDATION_ERROR", "当前题目不是客观题")
    if not isinstance(selected_orders, list) or not selected_orders:
        raise AppError(400, "VALIDATION_ERROR", "请至少选择一个选项")
    if len(set(selected_orders)) != len(selected_orders):
        raise AppError(400, "VALIDATION_ERROR", "所选选项不可重复")
    valid_orders = {opt["option_order"] for opt in options}
    selected = set(selected_orders)
    if not selected <= valid_orders:
        raise AppError(400, "VALIDATION_ERROR", "所选选项不在当前题目选项范围内")
    if question_type in {"single", "judgment"} and len(selected) != 1:
        raise AppError(400, "VALIDATION_ERROR", "单选题和判断题只能选择一个选项")
    correct_orders = {opt["option_order"] for opt in options if opt["is_correct"]}
    return selected == correct_orders, selected


def _serialize_options(db, question_ids: list[int], *, include_answer: bool) -> dict[int, list]:
    if not question_ids:
        return {}
    cols = [qo.question_id, qo.option_order, qo.content]
    if include_answer:
        cols.append(qo.is_correct)
    result: dict[int, list] = {}
    for row in db.execute(
        select(*cols).where(qo.question_id.in_(question_ids)).order_by(qo.option_order)
    ).mappings():
        item = {"option_order": row["option_order"], "content": row["content"]}
        if include_answer:
            item["is_correct"] = bool(row["is_correct"])
        result.setdefault(row["question_id"], []).append(item)
    return result


def _recalculate_session(db, session_id: int, now):
    counts = dict(
        db.execute(
            select(psi.item_status, func.count())
            .where(psi.session_id == session_id)
            .group_by(psi.item_status)
        ).all()
    )
    pending_count = int(counts.get("pending", 0))
    answered_count = int(counts.get("answered", 0))
    if pending_count == 0 and answered_count > 0:
        values = dict(status="completed", completed_at=now, question_count=answered_count)
    elif pending_count == 0:
        values = dict(status="abandoned", completed_at=None, question_count=0)
    else:
        values = dict(question_count=pending_count + answered_count)
    db.execute(update(m.practice_session).where(ps.id == session_id).values(**values))


def _session_summary(db, row) -> dict:
    item = dict(row)
    stage_name = None
    subject_name = None
    if item["stage_id"] is not None:
        meta = (
            db.execute(
                select(t.name.label("stage_name"), s.name.label("subject_name"))
                .select_from(active_stage_join)
                .where(t.id == item["stage_id"])
            )
            .mappings()
            .first()
        )
        if meta:
            stage_name = meta["stage_name"]
            subject_name = meta["subject_name"]
    ans_stats = db.execute(
        select(func.count(), func.coalesce(func.sum(pa.is_correct), 0)).where(
            pa.session_id == item["id"]
        )
    ).one()
    item.pop("in_progress_guard", None)
    item["stage_name"] = stage_name
    item["subject_name"] = subject_name
    item["answered_count"] = int(ans_stats[0])
    item["correct_count"] = int(ans_stats[1])
    return item


def _attempt_dict(db, answer_row) -> dict:
    options = [
        {
            "option_order": row["option_order"],
            "content_snapshot": row["content_snapshot"],
            "is_correct_snapshot": bool(row["is_correct_snapshot"]),
            "is_selected": bool(row["is_selected"]),
        }
        for row in db.execute(
            select(m.practice_answer_option)
            .where(pao.practice_answer_id == answer_row["id"])
            .order_by(pao.option_order)
        ).mappings()
    ]
    return {
        "question_id": answer_row["question_id"],
        "is_correct": bool(answer_row["is_correct"]),
        "answered_at": answer_row["answered_at"],
        "question_type_snapshot": answer_row["question_type_snapshot"],
        "prompt_snapshot": answer_row["prompt_snapshot"],
        "explanation_snapshot": answer_row["explanation_snapshot"],
        "submitted_answer": answer_row["submitted_answer"],
        "reference_answer_snapshot": answer_row["reference_answer_snapshot"],
        "ai_score": answer_row["ai_score"],
        "ai_feedback": answer_row["ai_feedback"],
        "ai_key_points": answer_row["ai_key_points"] or [],
        "options": options,
    }


def _update_mistake(db, student_id: int, question_id: int, answer_id: int, is_correct: bool, now):
    existing = (
        db.execute(
            select(m.mistake_record)
            .where(mr.student_id == student_id, mr.question_id == question_id)
            .with_for_update()
        )
        .mappings()
        .first()
    )
    if is_correct:
        if existing and existing["removed_at"] is None and existing["consecutive_correct"] < 3:
            db.execute(
                update(m.mistake_record)
                .where(mr.id == existing["id"])
                .values(consecutive_correct=existing["consecutive_correct"] + 1)
            )
        return
    if existing is None:
        db.execute(
            insert(m.mistake_record).values(
                student_id=student_id,
                question_id=question_id,
                last_wrong_answer_id=answer_id,
                error_count=1,
                consecutive_correct=0,
                last_wrong_at=now,
                removed_at=None,
            )
        )
    elif existing["removed_at"] is None and existing["consecutive_correct"] >= 3:
        # 未移除的已掌握题再次答错保持已掌握，仅增加累计错误次数。
        db.execute(
            update(m.mistake_record)
            .where(mr.id == existing["id"])
            .values(
                last_wrong_answer_id=answer_id,
                error_count=existing["error_count"] + 1,
                last_wrong_at=now,
            )
        )
    else:
        db.execute(
            update(m.mistake_record)
            .where(mr.id == existing["id"])
            .values(
                last_wrong_answer_id=answer_id,
                error_count=existing["error_count"] + 1,
                consecutive_correct=0,
                last_wrong_at=now,
                removed_at=None,
            )
        )


def _completed_stage_ids(db, student_id: int, stage_ids: list[int]) -> set[int]:
    if not stage_ids:
        return set()
    practiced = set(
        db.execute(
            select(ps.stage_id.distinct()).where(
                ps.student_id == student_id,
                ps.session_type == "stage",
                ps.status == "completed",
                ps.stage_id.in_(stage_ids),
            )
        ).scalars()
    )
    if not practiced:
        return set()
    published_courses = list(
        db.execute(
            select(c.id, c.stage_id, c.total_episodes).where(
                c.stage_id.in_(practiced),
                c.status == "published",
                c.deleted_at.is_(None),
            )
        ).mappings()
    )
    if not published_courses:
        return set()
    course_ids = [row["id"] for row in published_courses]
    completed_eps = dict(
        db.execute(
            select(sec.course_id, func.count())
            .select_from(m.student_episode_completion.join(m.course, c.id == sec.course_id))
            .where(
                sec.student_id == student_id,
                sec.course_id.in_(course_ids),
                sec.revoked_at.is_(None),
                sec.episode_number <= c.total_episodes,
            )
            .group_by(sec.course_id)
        ).all()
    )
    by_stage: dict[int, list[dict]] = {}
    for row in published_courses:
        by_stage.setdefault(row["stage_id"], []).append(row)
    return {
        stage_id
        for stage_id, rows in by_stage.items()
        if rows and all(completed_eps.get(r["id"], 0) == r["total_episodes"] for r in rows)
    }


class PracticeService:
    def __init__(self, engine, signer: PresentationSigner):
        self.engine = engine
        self.signer = signer

    def question_bank_subjects(self) -> list[dict]:
        stage_totals = (
            select(t.subject_id, func.count().label("stage_count"))
            .where(t.deleted_at.is_(None), t.is_enabled == 1)
            .group_by(t.subject_id)
            .subquery()
        )
        question_totals = (
            select(t.subject_id, func.count().label("question_count"))
            .select_from(available_question_from)
            .where(available_question_where)
            .group_by(t.subject_id)
            .subquery()
        )
        query = (
            select(
                s.id,
                s.name,
                s.icon,
                s.theme_color,
                s.description,
                s.sort_order,
                func.coalesce(stage_totals.c.stage_count, 0).label("stage_count"),
                func.coalesce(question_totals.c.question_count, 0).label("question_count"),
            )
            .outerjoin(stage_totals, stage_totals.c.subject_id == s.id)
            .outerjoin(question_totals, question_totals.c.subject_id == s.id)
            .where(s.deleted_at.is_(None))
            .order_by(s.sort_order, s.id)
        )
        with self.engine.connect() as db:
            return [dict(row) for row in db.execute(query).mappings()]

    def subject_stages(
        self,
        subject_id: int,
        student_id: int | None,
        page: int,
        page_size: int,
        *,
        has_questions: bool = False,
    ) -> dict:
        counts = (
            select(
                q.stage_id,
                func.count().label("question_count"),
                func.sum(case((q.question_type != "short_answer", 1), else_=0)).label(
                    "objective_count"
                ),
                func.sum(case((q.question_type == "short_answer", 1), else_=0)).label(
                    "short_answer_count"
                ),
            )
            .where(q.status == "published", q.deleted_at.is_(None))
            .group_by(q.stage_id)
            .subquery()
        )
        query = (
            select(
                t.id,
                t.subject_id,
                t.name,
                t.icon,
                t.sort_order,
                t.is_enabled,
                func.coalesce(counts.c.question_count, 0).label("question_count"),
                func.coalesce(counts.c.objective_count, 0).label("objective_count"),
                func.coalesce(counts.c.short_answer_count, 0).label("short_answer_count"),
            )
            .outerjoin(counts, counts.c.stage_id == t.id)
            .where(t.subject_id == subject_id, t.deleted_at.is_(None), t.is_enabled == 1)
        )
        if has_questions:
            query = query.where(func.coalesce(counts.c.question_count, 0) > 0)
        with self.engine.connect() as db:
            exists_subject = db.execute(
                select(s.id).where(s.id == subject_id, s.deleted_at.is_(None))
            ).first()
            if not exists_subject:
                raise AppError(404, "NOT_FOUND", "学科不存在")
            data = pagination(db, query, (t.sort_order, t.id), page, page_size)
            stage_ids = [row["id"] for row in data["items"]]
            completed = (
                _completed_stage_ids(db, student_id, stage_ids)
                if student_id is not None and stage_ids
                else set()
            )
            for row in data["items"]:
                row["is_enabled"] = bool(row["is_enabled"])
                row["question_count"] = int(row["question_count"])
                row["objective_count"] = int(row["objective_count"])
                row["short_answer_count"] = int(row["short_answer_count"])
                if student_id is not None:
                    row["is_completed"] = row["id"] in completed
            return data

    def stage_questions(
        self,
        stage_id: int,
        question_type: str | None,
        difficulty: str | None,
        keyword: str,
        page: int,
        page_size: int,
    ) -> dict:
        with self.engine.connect() as db:
            stage_row = db.execute(
                select(t.id)
                .select_from(active_stage_join)
                .where(t.id == stage_id, active_stage_where)
            ).first()
            if not stage_row:
                raise AppError(404, "NOT_FOUND", "阶段不存在或已停用")
            query = select(
                q.id,
                q.stage_id,
                q.question_type,
                q.difficulty,
                q.prompt,
                q.tags,
            ).where(q.stage_id == stage_id, q.status == "published", q.deleted_at.is_(None))
            if question_type:
                query = query.where(q.question_type == question_type)
            if difficulty:
                query = query.where(q.difficulty == difficulty)
            if keyword:
                query = query.where(q.prompt.contains(keyword, autoescape=True))
            return pagination(db, query, (q.id,), page, page_size)

    def question_detail(self, question_id: int) -> dict:
        with self.engine.connect() as db:
            row = (
                db.execute(
                    select(
                        q.id,
                        q.stage_id,
                        q.question_type,
                        q.difficulty,
                        q.prompt,
                        q.tags,
                        q.explanation,
                        q.reference_answer,
                        t.name.label("stage_name"),
                        s.id.label("subject_id"),
                        s.name.label("subject_name"),
                    )
                    .select_from(available_question_from)
                    .where(q.id == question_id, available_question_where)
                )
                .mappings()
                .first()
            )
            if not row:
                raise AppError(404, "NOT_FOUND", "题目不存在或已下架")
            options = _serialize_options(db, [question_id], include_answer=True).get(
                question_id, []
            )
            return {
                "question": {
                    "id": row["id"],
                    "stage_id": row["stage_id"],
                    "stage_name": row["stage_name"],
                    "subject_id": row["subject_id"],
                    "subject_name": row["subject_name"],
                    "question_type": row["question_type"],
                    "difficulty": row["difficulty"],
                    "prompt": row["prompt"],
                    "tags": row["tags"] or [],
                },
                "options": options,
                "reference_answer": row["reference_answer"],
                "explanation": row["explanation"],
            }

    def student_statistics(self, student_id: int) -> dict:
        with self.engine.connect() as db:
            base = learning_statistics(db, [student_id])[student_id]
            today_shanghai = func.date(func.convert_tz(func.utc_timestamp(), "+00:00", "+08:00"))
            answer_day = func.date(func.convert_tz(pa.answered_at, "+00:00", "+08:00"))
            today_count = db.execute(
                select(func.count())
                .select_from(m.practice_answer.join(m.practice_session, ps.id == pa.session_id))
                .where(ps.student_id == student_id, answer_day == today_shanghai)
            ).scalar_one()
            mistake_count = db.execute(
                select(func.count())
                .select_from(m.mistake_record)
                .where(
                    mr.student_id == student_id,
                    mr.removed_at.is_(None),
                    mr.consecutive_correct < 3,
                )
            ).scalar_one()
            return {
                **base,
                "today_answered_count": int(today_count),
                "mistake_count": int(mistake_count),
            }

    def create_session(
        self,
        student_id: int,
        *,
        session_type: str,
        stage_id: int | None,
        order_mode: str,
        question_type: str | None,
        question_limit: int,
        question_id: int | None = None,
    ) -> dict:
        if session_type == "stage" and stage_id is None:
            raise AppError(400, "VALIDATION_ERROR", "阶段练习必须指定 stage_id")
        if session_type != "stage" and stage_id is not None:
            raise AppError(400, "VALIDATION_ERROR", "随机练习和错题复习不可指定 stage_id")
        if question_id is not None and session_type != "mistake":
            raise AppError(400, "VALIDATION_ERROR", "仅错题重做支持指定 question_id")

        with self.engine.begin() as db:
            # 锁定当前学员行，串行化轮次创建，避免并发绕过单轮限制。
            db.execute(select(m.student.c.id).where(m.student.c.id == student_id).with_for_update())
            active = db.execute(
                select(ps.id).where(ps.student_id == student_id, ps.status == "in_progress")
            ).first()
            if active:
                raise AppError(
                    409, "ACTIVE_PRACTICE_EXISTS", "当前已有进行中的练习，请先继续或放弃旧练习"
                )

            if session_type == "stage":
                valid_stage = db.execute(
                    select(t.id)
                    .select_from(active_stage_join)
                    .where(t.id == stage_id, active_stage_where)
                ).first()
                if not valid_stage:
                    raise AppError(404, "NOT_FOUND", "阶段不存在或已停用")
                query = (
                    select(q.id)
                    .select_from(available_question_from)
                    .where(available_question_where, q.stage_id == stage_id)
                )
            elif session_type == "random":
                query = (
                    select(q.id)
                    .select_from(available_question_from)
                    .where(available_question_where)
                )
            elif session_type == "mistake" and question_id is not None:
                query = (
                    select(q.id)
                    .select_from(
                        m.mistake_record.join(available_question_from, q.id == mr.question_id)
                    )
                    .where(
                        available_question_where,
                        mr.student_id == student_id,
                        mr.question_id == question_id,
                        mr.removed_at.is_(None),
                    )
                )
            else:
                query = (
                    select(q.id)
                    .select_from(
                        m.mistake_record.join(available_question_from, q.id == mr.question_id)
                    )
                    .where(
                        available_question_where,
                        mr.student_id == student_id,
                        mr.removed_at.is_(None),
                        mr.consecutive_correct < 3,
                    )
                )
            if question_type:
                query = query.where(q.question_type == question_type)

            candidate_ids = list(db.execute(query.order_by(q.id)).scalars())
            if not candidate_ids:
                msg = (
                    "该错题已下架或暂不可重做"
                    if question_id is not None
                    else "当前条件下暂无可练习的已上架题目"
                )
                raise AppError(409, "NO_QUESTIONS", msg)

            limit = max(1, min(int(question_limit), 10))
            if order_mode == "sequential":
                selected_ids = candidate_ids[:limit]
            else:
                selected_ids = random.sample(candidate_ids, min(limit, len(candidate_ids)))

            now = utc_now()
            try:
                session_id = db.execute(
                    insert(m.practice_session).values(
                        student_id=student_id,
                        session_type=session_type,
                        stage_id=stage_id,
                        status="in_progress",
                        question_count=len(selected_ids),
                        started_at=now,
                        completed_at=None,
                    )
                ).inserted_primary_key[0]
            except IntegrityError as exc:
                raise AppError(
                    409, "ACTIVE_PRACTICE_EXISTS", "当前已有进行中的练习，请先继续或放弃旧练习"
                ) from exc

            db.execute(
                insert(m.practice_session_item),
                [
                    {
                        "session_id": session_id,
                        "question_id": qid,
                        "question_order": index,
                        "presented_fingerprint": None,
                        "item_status": "pending",
                        "created_at": now,
                        "updated_at": now,
                    }
                    for index, qid in enumerate(selected_ids, 1)
                ],
            )
            row = db.execute(select(m.practice_session).where(ps.id == session_id)).mappings().one()
            return _session_summary(db, row)

    def list_sessions(
        self,
        student_id: int,
        status: str | None,
        session_type: str | None,
        page: int,
        page_size: int,
    ) -> dict:
        query = select(m.practice_session).where(ps.student_id == student_id)
        if status:
            query = query.where(ps.status == status)
        if session_type:
            query = query.where(ps.session_type == session_type)
        with self.engine.connect() as db:
            page_data = pagination(db, query, (ps.started_at.desc(), ps.id.desc()), page, page_size)
            page_data["items"] = [_session_summary(db, row) for row in page_data["items"]]
            return page_data

    def get_session_detail(self, student_id: int, session_id: int) -> dict:
        with self.engine.connect() as db:
            session_row = (
                db.execute(
                    select(m.practice_session).where(
                        ps.id == session_id, ps.student_id == student_id
                    )
                )
                .mappings()
                .first()
            )
            if not session_row:
                raise AppError(404, "NOT_FOUND", "练习记录不存在")

            item_rows = list(
                db.execute(
                    select(
                        psi.question_id,
                        psi.question_order,
                        psi.item_status,
                        q.question_type,
                        q.difficulty,
                    )
                    .outerjoin(m.question, q.id == psi.question_id)
                    .where(psi.session_id == session_id)
                    .order_by(psi.question_order)
                ).mappings()
            )
            answers = {
                row["question_id"]: _attempt_dict(db, row)
                for row in db.execute(
                    select(m.practice_answer).where(pa.session_id == session_id)
                ).mappings()
            }
            items = [
                {
                    "question_id": row["question_id"],
                    "question_order": row["question_order"],
                    "item_status": row["item_status"],
                    "question_type": row["question_type"],
                    "difficulty": row["difficulty"],
                    "attempt": answers.get(row["question_id"]),
                }
                for row in item_rows
            ]
            return {"session": _session_summary(db, session_row), "items": items}

    def abandon_session(self, student_id: int, session_id: int) -> dict:
        with self.engine.begin() as db:
            session_row = (
                db.execute(
                    select(m.practice_session)
                    .where(ps.id == session_id, ps.student_id == student_id)
                    .with_for_update()
                )
                .mappings()
                .first()
            )
            if not session_row:
                raise AppError(404, "NOT_FOUND", "练习记录不存在")
            if session_row["status"] == "completed":
                raise AppError(409, "CONFLICT", "已完成的练习不可放弃")
            if session_row["status"] == "in_progress":
                db.execute(
                    update(m.practice_session)
                    .where(ps.id == session_id)
                    .values(status="abandoned", completed_at=None)
                )
                session_row = (
                    db.execute(select(m.practice_session).where(ps.id == session_id))
                    .mappings()
                    .one()
                )
            return _session_summary(db, session_row)

    def present_question(self, student_id: int, session_id: int, question_id: int) -> dict:
        with self.engine.begin() as db:
            session_row = (
                db.execute(
                    select(m.practice_session)
                    .where(ps.id == session_id, ps.student_id == student_id)
                    .with_for_update()
                )
                .mappings()
                .first()
            )
            if not session_row:
                raise AppError(404, "NOT_FOUND", "练习记录不存在")
            if session_row["status"] != "in_progress":
                raise AppError(409, "CONFLICT", "该练习已结束")
            item = (
                db.execute(
                    select(m.practice_session_item)
                    .where(psi.session_id == session_id, psi.question_id == question_id)
                    .with_for_update()
                )
                .mappings()
                .first()
            )
            if not item:
                raise AppError(404, "NOT_FOUND", "本题不在当前练习中")
            if item["item_status"] == "answered":
                raise AppError(409, "CONFLICT", "本题已作答")
            if item["item_status"] == "removed":
                raise AppError(409, "QUESTION_UNAVAILABLE", "本题已下架或暂不可用")

            question_row = (
                db.execute(
                    select(
                        q.id,
                        q.stage_id,
                        q.question_type,
                        q.difficulty,
                        q.prompt,
                        q.tags,
                        q.answer_revision,
                        t.name.label("stage_name"),
                        s.id.label("subject_id"),
                        s.name.label("subject_name"),
                    )
                    .select_from(available_question_from)
                    .where(q.id == question_id, available_question_where)
                )
                .mappings()
                .first()
            )
            if not question_row:
                now = utc_now()
                db.execute(
                    update(m.practice_session_item)
                    .where(psi.id == item["id"])
                    .values(item_status="removed", updated_at=now)
                )
                _recalculate_session(db, session_id, now)
                raise AppError(409, "QUESTION_UNAVAILABLE", "本题已下架或暂不可用，已从本轮移除")

            options = _serialize_options(db, [question_id], include_answer=False).get(
                question_id, []
            )
            token = self.signer.issue(
                student_id=student_id,
                session_id=session_id,
                question_id=question_id,
                revision=question_row["answer_revision"],
            )
            return {
                "question": {
                    "id": question_row["id"],
                    "stage_id": question_row["stage_id"],
                    "stage_name": question_row["stage_name"],
                    "subject_id": question_row["subject_id"],
                    "subject_name": question_row["subject_name"],
                    "question_type": question_row["question_type"],
                    "difficulty": question_row["difficulty"],
                    "prompt": question_row["prompt"],
                    "tags": question_row["tags"] or [],
                },
                "options": options,
                "presentation_token": token,
            }

    def _remove_unavailable_and_raise(self, session_id: int, item_id: int):
        now = utc_now()
        with self.engine.begin() as db:
            db.execute(
                update(m.practice_session_item)
                .where(psi.id == item_id, psi.item_status == "pending")
                .values(item_status="removed", updated_at=now)
            )
            _recalculate_session(db, session_id, now)
        raise AppError(409, "QUESTION_UNAVAILABLE", "本题已下架或暂不可用，已从本轮移除")

    def submit_answer(
        self,
        student_id: int,
        session_id: int,
        question_id: int,
        *,
        presentation_token: str,
        selected_orders: list[int] | None,
        submitted_answer: str | None,
        grader,
    ) -> dict:
        token_revision = self.signer.verify(
            presentation_token,
            student_id=student_id,
            session_id=session_id,
            question_id=question_id,
        )

        # 第一阶段：无长锁只读校验（避免调用外部 LLM 时持有 MySQL 行锁）。
        with self.engine.connect() as db:
            session_row = (
                db.execute(
                    select(m.practice_session).where(
                        ps.id == session_id, ps.student_id == student_id
                    )
                )
                .mappings()
                .first()
            )
            if not session_row:
                raise AppError(404, "NOT_FOUND", "练习记录不存在")
            existing_answer = (
                db.execute(
                    select(m.practice_answer).where(
                        pa.session_id == session_id, pa.question_id == question_id
                    )
                )
                .mappings()
                .first()
            )
            if existing_answer:
                return {
                    "attempt": _attempt_dict(db, existing_answer),
                    "session": _session_summary(db, session_row),
                }
            if session_row["status"] != "in_progress":
                raise AppError(409, "CONFLICT", "该练习已结束，无法继续提交")
            item = (
                db.execute(
                    select(m.practice_session_item).where(
                        psi.session_id == session_id, psi.question_id == question_id
                    )
                )
                .mappings()
                .first()
            )
            if not item:
                raise AppError(404, "NOT_FOUND", "本题不在当前练习中")
            if item["item_status"] == "removed":
                raise AppError(409, "QUESTION_UNAVAILABLE", "本题已下架或暂不可用")

            question_row = (
                db.execute(
                    select(m.question)
                    .select_from(available_question_from)
                    .where(q.id == question_id, available_question_where)
                )
                .mappings()
                .first()
            )
            if not question_row:
                question_missing = True
                item_id = item["id"]
                options = []
            else:
                question_missing = False
                item_id = item["id"]
                options = _serialize_options(db, [question_id], include_answer=True).get(
                    question_id, []
                )

        if question_missing:
            self._remove_unavailable_and_raise(session_id, item_id)

        if question_row["answer_revision"] != token_revision:
            raise AppError(409, "QUESTION_CHANGED", "题目内容已更新，请重新加载本题后再作答")

        question_type = question_row["question_type"]
        ai_result = None
        cleaned_answer = None
        selected_set: set[int] = set()

        if question_type == "short_answer":
            if selected_orders:
                raise AppError(400, "VALIDATION_ERROR", "简答题请提交文字作答")
            cleaned_answer = (submitted_answer or "").strip()
            if not cleaned_answer or len(cleaned_answer) > 4000:
                raise AppError(400, "VALIDATION_ERROR", "简答题作答须为 1–4000 个字符")
            ai_result = grader.grade(
                prompt=question_row["prompt"],
                reference_answer=question_row["reference_answer"],
                submitted_answer=cleaned_answer,
                explanation=question_row["explanation"],
            )
            is_correct = bool(ai_result["is_correct"])
        else:
            is_correct, selected_set = grade_objective(question_type, options, selected_orders)

        # 第二阶段：短写事务加锁二次核验并原子落库。
        now = utc_now()
        with self.engine.begin() as db:
            session_row = (
                db.execute(
                    select(m.practice_session)
                    .where(ps.id == session_id, ps.student_id == student_id)
                    .with_for_update()
                )
                .mappings()
                .first()
            )
            if not session_row:
                raise AppError(404, "NOT_FOUND", "练习记录不存在")
            existing_answer = (
                db.execute(
                    select(m.practice_answer)
                    .where(pa.session_id == session_id, pa.question_id == question_id)
                    .with_for_update()
                )
                .mappings()
                .first()
            )
            if existing_answer:
                return {
                    "attempt": _attempt_dict(db, existing_answer),
                    "session": _session_summary(db, session_row),
                }
            if session_row["status"] != "in_progress":
                raise AppError(409, "CONFLICT", "该练习已结束，无法提交作答")
            item = (
                db.execute(
                    select(m.practice_session_item)
                    .where(psi.session_id == session_id, psi.question_id == question_id)
                    .with_for_update()
                )
                .mappings()
                .first()
            )
            if not item or item["item_status"] == "removed":
                raise AppError(409, "QUESTION_UNAVAILABLE", "本题已下架或暂不可用")

            current_q = (
                db.execute(
                    select(m.question)
                    .select_from(available_question_from)
                    .where(q.id == question_id, available_question_where)
                    .with_for_update(read=True)
                )
                .mappings()
                .first()
            )
            if not current_q:
                db.execute(
                    update(m.practice_session_item)
                    .where(psi.id == item["id"])
                    .values(item_status="removed", updated_at=now)
                )
                _recalculate_session(db, session_id, now)
                raise AppError(409, "QUESTION_UNAVAILABLE", "本题已下架或暂不可用，已从本轮移除")
            if current_q["answer_revision"] != token_revision:
                raise AppError(409, "QUESTION_CHANGED", "题目内容已更新，请重新加载本题后再作答")

            answer_id = db.execute(
                insert(m.practice_answer).values(
                    session_id=session_id,
                    question_id=question_id,
                    question_type_snapshot=question_type,
                    prompt_snapshot=current_q["prompt"],
                    explanation_snapshot=current_q["explanation"],
                    is_correct=int(is_correct),
                    submitted_answer=cleaned_answer,
                    reference_answer_snapshot=(
                        current_q["reference_answer"] if question_type == "short_answer" else None
                    ),
                    ai_score=ai_result["score"] if ai_result else None,
                    ai_feedback=ai_result["feedback"] if ai_result else None,
                    ai_key_points=ai_result["key_points"] if ai_result else None,
                    answered_at=now,
                )
            ).inserted_primary_key[0]

            if question_type != "short_answer" and options:
                db.execute(
                    insert(m.practice_answer_option),
                    [
                        {
                            "practice_answer_id": answer_id,
                            "option_order": opt["option_order"],
                            "content_snapshot": opt["content"],
                            "is_correct_snapshot": int(bool(opt["is_correct"])),
                            "is_selected": int(opt["option_order"] in selected_set),
                        }
                        for opt in options
                    ],
                )

            db.execute(
                update(m.practice_session_item)
                .where(psi.id == item["id"])
                .values(item_status="answered", updated_at=now)
            )
            _update_mistake(db, student_id, question_id, answer_id, is_correct, now)
            _recalculate_session(db, session_id, now)

            saved_answer = (
                db.execute(select(m.practice_answer).where(pa.id == answer_id)).mappings().one()
            )
            updated_session = (
                db.execute(select(m.practice_session).where(ps.id == session_id)).mappings().one()
            )
            return {
                "attempt": _attempt_dict(db, saved_answer),
                "session": _session_summary(db, updated_session),
            }

    def list_mistakes(
        self,
        student_id: int,
        *,
        status: str | None = None,
        level: str | None = None,
        subject_id: int | None = None,
        question_type: str | None = None,
        keyword: str = "",
        page: int = 1,
        page_size: int = 15,
    ) -> dict:
        query = (
            select(
                mr.id.label("mistake_id"),
                mr.question_id,
                mr.last_wrong_answer_id,
                mr.error_count,
                mr.consecutive_correct,
                mr.last_wrong_at,
                pa.answered_at,
                pa.question_type_snapshot,
                pa.prompt_snapshot,
                pa.explanation_snapshot,
                pa.is_correct,
                pa.submitted_answer,
                pa.reference_answer_snapshot,
                pa.ai_score,
                pa.ai_feedback,
                pa.ai_key_points,
                q.difficulty,
                q.stage_id,
                t.name.label("stage_name"),
                s.id.label("subject_id"),
                s.name.label("subject_name"),
                case((available_question_where, 1), else_=0).label("is_available"),
            )
            .select_from(
                m.mistake_record.join(m.practice_answer, pa.id == mr.last_wrong_answer_id)
                .outerjoin(m.question, q.id == mr.question_id)
                .outerjoin(m.stage, t.id == q.stage_id)
                .outerjoin(m.subject, s.id == t.subject_id)
            )
            .where(mr.student_id == student_id, mr.removed_at.is_(None))
        )
        if status == "pending":
            query = query.where(mr.consecutive_correct < 3)
        elif status == "mastered":
            query = query.where(mr.consecutive_correct >= 3)
        if level == "occasional":
            query = query.where(mr.error_count == 1)
        elif level == "repeated":
            query = query.where(mr.error_count == 2)
        elif level == "frequent":
            query = query.where(mr.error_count >= 3)
        if subject_id is not None:
            query = query.where(s.id == subject_id)
        if question_type:
            query = query.where(pa.question_type_snapshot == question_type)
        if keyword:
            query = query.where(pa.prompt_snapshot.contains(keyword, autoescape=True))

        with self.engine.connect() as db:
            page_data = pagination(
                db, query, (mr.last_wrong_at.desc(), mr.id.desc()), page, page_size
            )
            answer_ids = [row["last_wrong_answer_id"] for row in page_data["items"]]
            options_map: dict[int, list[dict]] = {}
            if answer_ids:
                for opt in db.execute(
                    select(m.practice_answer_option)
                    .where(pao.practice_answer_id.in_(answer_ids))
                    .order_by(pao.practice_answer_id, pao.option_order)
                ).mappings():
                    options_map.setdefault(opt["practice_answer_id"], []).append(
                        {
                            "option_order": opt["option_order"],
                            "content_snapshot": opt["content_snapshot"],
                            "is_correct_snapshot": bool(opt["is_correct_snapshot"]),
                            "is_selected": bool(opt["is_selected"]),
                        }
                    )

            pending_reviewable = db.execute(
                select(func.count())
                .select_from(m.mistake_record.join(available_question_from, q.id == mr.question_id))
                .where(
                    available_question_where,
                    mr.student_id == student_id,
                    mr.removed_at.is_(None),
                    mr.consecutive_correct < 3,
                )
            ).scalar_one()

            items = []
            for row in page_data["items"]:
                err_count = int(row["error_count"])
                item_level = (
                    "frequent" if err_count >= 3 else "repeated" if err_count == 2 else "occasional"
                )
                consecutive = int(row["consecutive_correct"])
                items.append(
                    {
                        "question_id": row["question_id"],
                        "error_count": err_count,
                        "consecutive_correct": consecutive,
                        "last_wrong_at": row["last_wrong_at"],
                        "mastered": consecutive >= 3,
                        "level": item_level,
                        "available": bool(row["is_available"]),
                        "subject_id": row["subject_id"],
                        "subject_name": row["subject_name"],
                        "stage_id": row["stage_id"],
                        "stage_name": row["stage_name"],
                        "difficulty": row["difficulty"],
                        "last_wrong": {
                            "question_id": row["question_id"],
                            "is_correct": bool(row["is_correct"]),
                            "answered_at": row["answered_at"],
                            "question_type_snapshot": row["question_type_snapshot"],
                            "prompt_snapshot": row["prompt_snapshot"],
                            "explanation_snapshot": row["explanation_snapshot"],
                            "submitted_answer": row["submitted_answer"],
                            "reference_answer_snapshot": row["reference_answer_snapshot"],
                            "ai_score": row["ai_score"],
                            "ai_feedback": row["ai_feedback"],
                            "ai_key_points": row["ai_key_points"] or [],
                            "options": options_map.get(row["last_wrong_answer_id"], []),
                        },
                    }
                )
            page_data["items"] = items
            page_data["pending_reviewable_count"] = int(pending_reviewable)
            return page_data

    def remove_mistake(self, student_id: int, question_id: int) -> None:
        with self.engine.begin() as db:
            res = db.execute(
                update(m.mistake_record)
                .where(
                    mr.student_id == student_id,
                    mr.question_id == question_id,
                    mr.removed_at.is_(None),
                )
                .values(removed_at=utc_now())
            )
            if res.rowcount == 0:
                raise AppError(404, "NOT_FOUND", "错题记录不存在或已移除")
