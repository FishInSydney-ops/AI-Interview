"""Student AI mock interview service: fixed intro, dynamic bank selection, 1-2 follow-ups,
and unified post-interview AI grading."""

import logging
import random
import re
from datetime import datetime, timedelta, timezone

from sqlalchemy import and_, case, func, insert, or_, select, update
from sqlalchemy.exc import IntegrityError

from app.common.errors import AppError
from app.infrastructure import models as m
from app.modules.admin_auth.security import utc_now
from app.modules.portal.interview_llm import build_fallback_report
from app.modules.portal.interview_pdf import build_interview_report_pdf
from app.modules.routes.service import pagination

logger = logging.getLogger("yunshu.interview")

SHANGHAI_TZ = timezone(timedelta(hours=8))
PASS_SCORE = 6
ALLOWED_QUESTION_COUNTS = (3, 5, 8, 10, 15)
MAX_FOLLOWUPS_PER_QUESTION = 2
CANDIDATE_POOL_LIMIT = 40

FIXED_INTRO_QUESTION = "请先介绍一下你自己，以及你熟悉的技术栈和最近所做的项目。"

s = m.subject.c
iq = m.interview_question.c
ises = m.interview_session.c
iitem = m.interview_session_item.c
imsg = m.interview_message.c

DIFFICULTY_LABELS = {
    "easy": "简单",
    "medium": "中等",
    "hard": "困难",
}

_TOKEN_RE = re.compile(r"[A-Za-z][A-Za-z0-9_+.#-]{1,24}|[\u4e00-\u9fff]{2,6}")


def _shanghai_day_bounds_utc(now: datetime | None = None) -> tuple[datetime, datetime]:
    current = now or utc_now()
    if current.tzinfo is None:
        current = current.replace(tzinfo=timezone.utc)
    local_now = current.astimezone(SHANGHAI_TZ)
    local_start = local_now.replace(hour=0, minute=0, second=0, microsecond=0)
    utc_start = local_start.astimezone(timezone.utc).replace(tzinfo=None)
    utc_end = (local_start + timedelta(days=1)).astimezone(timezone.utc).replace(tzinfo=None)
    return utc_start, utc_end


def _counted_today_clause(utc_start: datetime, utc_end: datetime):
    # Count a session toward daily quota if still active, completed, or >= 1 question answered.
    return and_(
        ises.started_at >= utc_start,
        ises.started_at < utc_end,
        or_(ises.status.in_(["in_progress", "completed"]), ises.answered_count > 0),
    )


def _short_title(prompt: str, topic: str | None) -> str:
    if topic and topic.strip():
        return topic.strip()[:20]
    cleaned = " ".join(prompt.split())
    return (cleaned[:18] + "…") if len(cleaned) > 18 else cleaned


def _extract_followups(row: dict) -> list[dict]:
    raw = row.get("followups_json")
    if isinstance(raw, list) and raw:
        result = []
        for entry in raw:
            if isinstance(entry, dict) and entry.get("question"):
                result.append(
                    {
                        "question": str(entry["question"]),
                        "answer": str(entry["answer"]) if entry.get("answer") else None,
                    }
                )
        if result:
            return result
    if row.get("followup_question"):
        return [
            {
                "question": str(row["followup_question"]),
                "answer": str(row["followup_answer"]) if row.get("followup_answer") else None,
            }
        ]
    return []


def _serialize_session(row) -> dict:
    item = dict(row)
    item.pop("in_progress_guard", None)
    item["has_intro"] = bool(item.get("has_intro"))
    return item


def _serialize_item_for_live(row, *, reveal_all: bool) -> dict:
    status = row["status"]
    revealed = reveal_all or status in {"asking", "followup", "answered", "skipped"}
    followups = _extract_followups(row) if revealed else []
    followup_count = int(row.get("followup_count") or len(followups))
    return {
        "question_order": row["question_order"],
        "topic": row["topic_snapshot"],
        "difficulty": row["difficulty_snapshot"],
        "status": status,
        "short_title": _short_title(row["prompt_snapshot"], row["topic_snapshot"])
        if revealed
        else None,
        "prompt": row["prompt_snapshot"] if revealed else None,
        "initial_answer": row["initial_answer"] if revealed else None,
        "followup_question": row["followup_question"] if revealed else None,
        "followup_answer": row["followup_answer"] if revealed else None,
        "followup_count": followup_count,
        "followups": followups,
        "ai_score": row["ai_score"] if reveal_all else None,
        "ai_feedback": row["ai_feedback"] if reveal_all else None,
        "ai_key_points": (row["ai_key_points"] or []) if reveal_all else [],
        "reference_answer": row["reference_answer_snapshot"] if reveal_all else None,
    }


def _serialize_message(row) -> dict:
    return {
        "id": row["id"],
        "item_order": row["item_order"],
        "role": row["role"],
        "message_type": row["message_type"],
        "content": row["content"],
        "score": row["score"],
        "created_at": row["created_at"],
    }


def _average_score(db, session_id: int, status: str) -> float | None:
    if status != "completed":
        return None
    avg = db.scalar(
        select(func.avg(iitem.ai_score)).where(
            iitem.session_id == session_id, iitem.ai_score.is_not(None)
        )
    )
    return round(float(avg), 1) if avg is not None else None


def _compute_scores(items: list[dict]) -> tuple[int, int, int]:
    scored = [int(item["ai_score"]) for item in items if item.get("ai_score") is not None]
    if not scored:
        return 0, 0, 0
    total_score = max(0, min(100, int(round(sum(scored) / len(scored) * 10))))
    passed = sum(1 for val in scored if val >= PASS_SCORE)
    accuracy_rate = int(round(passed / len(scored) * 100))
    return len(scored), total_score, accuracy_rate


def _intro_prompt_text(subject_name: str, difficulty: str, question_count: int) -> str:
    diff_label = DIFFICULTY_LABELS.get(difficulty, difficulty)
    return (
        f"你好，我是你的 AI 面试官。今天我们将进行一场「{subject_name}」方向的"
        f"{diff_label}难度模拟面试（共 {question_count} 道正式面试题，"
        "开场自我介绍与追问不计入题数，所有题目将在面试结束后统一由 AI 评分）。\n\n"
        f"{FIXED_INTRO_QUESTION}"
    )


def _question_prompt_text(order: int, total: int, prompt: str, *, lead: str | None = None) -> str:
    header = f"第 {order} / {total} 题："
    if lead and lead.strip():
        return f"{lead.strip()}\n\n{header}\n{prompt}"
    return f"{header}\n{prompt}"


def _followup_prompt_text(round_num: int, comment: str, followup_question: str) -> str:
    return f"{comment.strip()}\n\n【追问 · 第 {round_num} 轮】\n{followup_question.strip()}"


def _closing_message_text(subject_name: str, total_score: int, answered_count: int) -> str:
    return (
        f"本次「{subject_name}」模拟面试已结束，共完成 {answered_count} 道主面试题。\n\n"
        f"AI 已对全部题目完成统一评分，综合评分 {total_score} / 100 分。"
        "你可以点击查看完整逐题点评与评估报告，或直接下载 PDF 复盘。"
    )


def _select_candidate_pool(
    db,
    *,
    subject_id: int,
    difficulty: str,
    excluded_ids: list[int],
    context_text: str,
    limit: int = CANDIDATE_POOL_LIMIT,
) -> list[dict]:
    conditions = [
        iq.subject_id == subject_id,
        iq.status == "published",
        iq.deleted_at.is_(None),
    ]
    if excluded_ids:
        conditions.append(iq.id.notin_(excluded_ids))
    rows = (
        db.execute(
            select(
                iq.id,
                iq.prompt,
                iq.reference_answer,
                iq.topic,
                iq.difficulty,
                iq.tags,
            ).where(*conditions)
        )
        .mappings()
        .all()
    )
    if not rows:
        return []

    tokens = {tok.lower() for tok in _TOKEN_RE.findall(context_text or "")}
    scored = []
    for row in rows:
        item = dict(row)
        haystack = " ".join(
            [
                str(item.get("topic") or ""),
                " ".join(item.get("tags") or []) if isinstance(item.get("tags"), list) else "",
                str(item.get("prompt") or "")[:300],
            ]
        ).lower()
        overlap = sum(1 for tok in tokens if tok in haystack) if tokens else 0
        diff_bonus = 2 if item["difficulty"] == difficulty else 0
        # Slight jitter keeps variety when multiple candidates share equal relevance.
        scored.append((overlap * 3 + diff_bonus, random.random(), item))
    scored.sort(key=lambda pair: (pair[0], pair[1]), reverse=True)
    return [pair[2] for pair in scored[:limit]]


def _load_trend(db, session_row: dict) -> dict | None:
    if session_row["status"] != "completed" or session_row["total_score"] is None:
        return None
    cutoff = session_row["completed_at"] or session_row["started_at"]
    prev = (
        db.execute(
            select(ises.id, ises.total_score, ises.completed_at)
            .where(
                ises.student_id == session_row["student_id"],
                ises.subject_id == session_row["subject_id"],
                ises.status == "completed",
                ises.id != session_row["id"],
                ises.total_score.is_not(None),
                or_(
                    ises.completed_at < cutoff,
                    and_(ises.completed_at == cutoff, ises.id < session_row["id"]),
                ),
            )
            .order_by(ises.completed_at.desc(), ises.id.desc())
            .limit(1)
        )
        .mappings()
        .first()
    )
    if not prev:
        return None
    previous_score = int(prev["total_score"])
    current_score = int(session_row["total_score"])
    return {
        "previous_session_id": prev["id"],
        "previous_score": previous_score,
        "delta": current_score - previous_score,
    }


def _safe_generate_report(
    agent,
    *,
    subject_name: str,
    difficulty: str,
    duration_seconds: int,
    total_score: int,
    accuracy_rate: int,
    items: list[dict],
) -> dict:
    try:
        return agent.generate_report(
            subject_name=subject_name,
            difficulty=difficulty,
            duration_seconds=duration_seconds,
            total_score=total_score,
            accuracy_rate=accuracy_rate,
            items=items,
        )
    except AppError as exc:
        logger.warning("interview_report_fallback code=%s", exc.code)
        return build_fallback_report(
            subject_name=subject_name,
            difficulty=difficulty,
            total_score=total_score,
            accuracy_rate=accuracy_rate,
            items=items,
        )


def _fetch_live_candidate(db, subject_id: int, question_id: int | None, excluded_ids: list[int]):
    if question_id is not None and question_id not in excluded_ids:
        row = (
            db.execute(
                select(iq.id, iq.prompt, iq.reference_answer, iq.topic, iq.difficulty).where(
                    iq.id == question_id,
                    iq.subject_id == subject_id,
                    iq.status == "published",
                    iq.deleted_at.is_(None),
                )
            )
            .mappings()
            .first()
        )
        if row:
            return dict(row)
    conditions = [
        iq.subject_id == subject_id,
        iq.status == "published",
        iq.deleted_at.is_(None),
    ]
    if excluded_ids:
        conditions.append(iq.id.notin_(excluded_ids))
    row = (
        db.execute(
            select(iq.id, iq.prompt, iq.reference_answer, iq.topic, iq.difficulty)
            .where(*conditions)
            .limit(1)
        )
        .mappings()
        .first()
    )
    return dict(row) if row else None


class InterviewService:
    def __init__(self, engine):
        self.engine = engine

    def get_config(
        self,
        student_id: int | None,
        *,
        ai_configured: bool,
        daily_quota: int,
        timeout_seconds: int,
    ) -> dict:
        with self.engine.connect() as db:
            counts = (
                select(
                    iq.subject_id,
                    func.count().label("total_count"),
                    func.sum(case((iq.difficulty == "easy", 1), else_=0)).label("easy_count"),
                    func.sum(case((iq.difficulty == "medium", 1), else_=0)).label("medium_count"),
                    func.sum(case((iq.difficulty == "hard", 1), else_=0)).label("hard_count"),
                )
                .where(iq.status == "published", iq.deleted_at.is_(None))
                .group_by(iq.subject_id)
                .subquery()
            )
            subject_rows = (
                db.execute(
                    select(
                        s.id,
                        s.name,
                        s.icon,
                        s.theme_color,
                        s.description,
                        s.sort_order,
                        func.coalesce(counts.c.total_count, 0).label("question_count"),
                        func.coalesce(counts.c.easy_count, 0).label("easy_count"),
                        func.coalesce(counts.c.medium_count, 0).label("medium_count"),
                        func.coalesce(counts.c.hard_count, 0).label("hard_count"),
                    )
                    .select_from(m.subject.outerjoin(counts, s.id == counts.c.subject_id))
                    .where(s.deleted_at.is_(None))
                    .order_by(s.sort_order, s.id)
                )
                .mappings()
                .all()
            )
            directions = [
                {
                    "id": row["id"],
                    "name": row["name"],
                    "icon": row["icon"],
                    "theme_color": row["theme_color"],
                    "description": row["description"],
                    "question_count": int(row["question_count"]),
                    "easy_count": int(row["easy_count"]),
                    "medium_count": int(row["medium_count"]),
                    "hard_count": int(row["hard_count"]),
                }
                for row in subject_rows
            ]

            today_used = 0
            active_session = None
            if student_id is not None:
                utc_start, utc_end = _shanghai_day_bounds_utc()
                counted = _counted_today_clause(utc_start, utc_end)
                today_used = int(
                    db.scalar(
                        select(func.count())
                        .select_from(m.interview_session)
                        .where(ises.student_id == student_id, counted)
                    )
                    or 0
                )
                active_row = (
                    db.execute(
                        select(m.interview_session).where(
                            ises.student_id == student_id, ises.status == "in_progress"
                        )
                    )
                    .mappings()
                    .first()
                )
                if active_row:
                    active_session = _serialize_session(active_row)

        return {
            "directions": directions,
            "question_count_options": list(ALLOWED_QUESTION_COUNTS),
            "answer_timeout_seconds": timeout_seconds,
            "daily_quota": daily_quota,
            "today_used_count": today_used if student_id is not None else None,
            "today_remaining_count": (
                max(0, daily_quota - today_used) if student_id is not None else None
            ),
            # Every interview now starts with the fixed self-introduction prompt.
            "will_ask_intro": True if student_id is not None else None,
            "active_session": active_session,
            "ai_configured": ai_configured,
        }

    def create_session(
        self,
        student_id: int,
        *,
        subject_id: int,
        difficulty: str,
        question_count: int,
        daily_quota: int,
        timeout_seconds: int,
    ) -> dict:
        if question_count not in ALLOWED_QUESTION_COUNTS:
            raise AppError(400, "VALIDATION_ERROR", "面试题目数量仅支持 3、5、8、10、15 题")
        now = utc_now()
        utc_start, utc_end = _shanghai_day_bounds_utc(now)

        try:
            with self.engine.begin() as db:
                student_row = db.execute(
                    select(m.student.c.id).where(m.student.c.id == student_id).with_for_update()
                ).first()
                if not student_row:
                    raise AppError(404, "NOT_FOUND", "学员账号不存在")

                existing = db.execute(
                    select(ises.id).where(
                        ises.student_id == student_id, ises.status == "in_progress"
                    )
                ).first()
                if existing:
                    raise AppError(
                        409,
                        "INTERVIEW_IN_PROGRESS",
                        "你有一场未完成的 AI 面试，请先继续或放弃后再发起新面试",
                    )

                counted = _counted_today_clause(utc_start, utc_end)
                today_used = int(
                    db.scalar(
                        select(func.count())
                        .select_from(m.interview_session)
                        .where(ises.student_id == student_id, counted)
                    )
                    or 0
                )
                if today_used >= daily_quota:
                    raise AppError(
                        429,
                        "DAILY_QUOTA_EXCEEDED",
                        f"今日 AI 面试次数已用完（每日限额 {daily_quota} 次），请明日 0 点后再试",
                    )

                subj = (
                    db.execute(
                        select(s.id, s.name).where(s.id == subject_id, s.deleted_at.is_(None))
                    )
                    .mappings()
                    .first()
                )
                if not subj:
                    raise AppError(404, "NOT_FOUND", "所选技术方向不存在或已下线")

                available_count = int(
                    db.scalar(
                        select(func.count())
                        .select_from(m.interview_question)
                        .where(
                            iq.subject_id == subject_id,
                            iq.status == "published",
                            iq.deleted_at.is_(None),
                        )
                    )
                    or 0
                )
                if available_count == 0:
                    raise AppError(
                        409,
                        "EMPTY_INTERVIEW_BANK",
                        "该方向暂无已上架面试题，请待题库补充后再试",
                    )

                actual_count = min(question_count, available_count)
                session_id = db.execute(
                    insert(m.interview_session).values(
                        student_id=student_id,
                        subject_id=subj["id"],
                        subject_name_snapshot=subj["name"],
                        difficulty=difficulty,
                        requested_count=question_count,
                        question_count=actual_count,
                        answer_timeout_seconds=timeout_seconds,
                        has_intro=1,
                        phase="intro",
                        current_order=0,
                        status="in_progress",
                        elapsed_seconds=0,
                        answered_count=0,
                        started_at=now,
                        completed_at=None,
                        updated_at=now,
                    )
                ).inserted_primary_key[0]

                # Do not pre-draw formal questions; they are selected dynamically from the bank.
                db.execute(
                    insert(m.interview_message).values(
                        session_id=session_id,
                        item_order=None,
                        role="ai",
                        message_type="intro_prompt",
                        content=_intro_prompt_text(subj["name"], difficulty, actual_count),
                        score=None,
                        created_at=now,
                    )
                )
        except IntegrityError:
            raise AppError(
                409,
                "INTERVIEW_IN_PROGRESS",
                "你有一场未完成的 AI 面试，请先继续或放弃后再发起新面试",
            ) from None

        return self.get_session_detail(student_id, session_id)

    def _get_owned_session(self, db, student_id: int, session_id: int, *, lock: bool = False):
        stmt = select(m.interview_session).where(
            ises.id == session_id, ises.student_id == student_id
        )
        if lock:
            stmt = stmt.with_for_update()
        row = db.execute(stmt).mappings().first()
        if not row:
            raise AppError(404, "NOT_FOUND", "面试记录不存在")
        return row

    def get_session_detail(self, student_id: int, session_id: int) -> dict:
        with self.engine.connect() as db:
            session_row = self._get_owned_session(db, student_id, session_id)
            reveal_all = session_row["status"] == "completed"
            items = (
                db.execute(
                    select(m.interview_session_item)
                    .where(iitem.session_id == session_id)
                    .order_by(iitem.question_order)
                )
                .mappings()
                .all()
            )
            messages = (
                db.execute(
                    select(m.interview_message)
                    .where(imsg.session_id == session_id)
                    .order_by(imsg.id)
                )
                .mappings()
                .all()
            )
            avg_score = _average_score(db, session_id, session_row["status"])

        return {
            "session": _serialize_session(session_row),
            "items": [_serialize_item_for_live(item, reveal_all=reveal_all) for item in items],
            "messages": [_serialize_message(msg) for msg in messages],
            "average_score": avg_score,
        }

    def _finalize_with_unified_scoring(
        self,
        student_id: int,
        session_id: int,
        *,
        elapsed_seconds: int,
        agent,
    ) -> list[int]:
        with self.engine.connect() as db:
            session_row = dict(self._get_owned_session(db, student_id, session_id))
            if session_row["status"] != "in_progress":
                return []
            student_intro = db.scalar(
                select(imsg.content)
                .where(imsg.session_id == session_id, imsg.message_type == "intro_answer")
                .limit(1)
            )
            all_items = [
                dict(r)
                for r in db.execute(
                    select(m.interview_session_item)
                    .where(iitem.session_id == session_id)
                    .order_by(iitem.question_order)
                )
                .mappings()
                .all()
            ]

        gradable = [
            item
            for item in all_items
            if item["status"] in {"answered", "followup"} and (item.get("initial_answer") or "")
        ]
        if not gradable:
            return []

        # Phase A: Unified batch grading outside DB transaction.
        grades = agent.grade_all_items(
            subject_name=session_row["subject_name_snapshot"],
            difficulty=session_row["difficulty"],
            student_intro=student_intro,
            items=gradable,
        )
        grade_by_order = {int(g["question_order"]): g for g in grades}
        for item in gradable:
            g = grade_by_order[int(item["question_order"])]
            item["ai_score"] = int(g["score"])
            item["ai_feedback"] = g["feedback"]
            item["ai_key_points"] = g["key_points"]

        answered_cnt, total_score, accuracy_rate = _compute_scores(gradable)
        duration = max(int(session_row["elapsed_seconds"]), int(elapsed_seconds))

        # Phase B: Generate overall report (fallback summary only if report LLM fails).
        report_data = _safe_generate_report(
            agent,
            subject_name=session_row["subject_name_snapshot"],
            difficulty=session_row["difficulty"],
            duration_seconds=duration,
            total_score=total_score,
            accuracy_rate=accuracy_rate,
            items=gradable,
        )

        # Phase C: Persist all question grades, report, and closing message in one short tx.
        done_at = utc_now()
        new_msg_ids: list[int] = []
        gradable_ids = {int(item["id"]) for item in gradable}
        with self.engine.begin() as db:
            locked = self._get_owned_session(db, student_id, session_id, lock=True)
            if locked["status"] != "in_progress":
                return []
            for item in gradable:
                db.execute(
                    update(m.interview_session_item)
                    .where(iitem.id == item["id"])
                    .values(
                        status="answered",
                        ai_score=item["ai_score"],
                        ai_feedback=item["ai_feedback"],
                        ai_key_points=item["ai_key_points"],
                        answered_at=item.get("answered_at") or done_at,
                    )
                )
            skip_ids = [int(i["id"]) for i in all_items if int(i["id"]) not in gradable_ids]
            if skip_ids:
                db.execute(
                    update(m.interview_session_item)
                    .where(iitem.id.in_(skip_ids))
                    .values(status="skipped")
                )
            msg_close = db.execute(
                insert(m.interview_message).values(
                    session_id=session_id,
                    item_order=None,
                    role="ai",
                    message_type="closing",
                    content=_closing_message_text(
                        locked["subject_name_snapshot"], total_score, answered_cnt
                    ),
                    score=None,
                    created_at=done_at,
                )
            ).inserted_primary_key[0]
            new_msg_ids.append(msg_close)
            db.execute(
                update(m.interview_session)
                .where(ises.id == session_id)
                .values(
                    status="completed",
                    phase="completed",
                    answered_count=answered_cnt,
                    total_score=total_score,
                    accuracy_rate=accuracy_rate,
                    report_json=report_data,
                    elapsed_seconds=max(int(locked["elapsed_seconds"]), duration),
                    completed_at=done_at,
                    updated_at=done_at,
                )
            )
        return new_msg_ids

    def submit_message(
        self,
        student_id: int,
        session_id: int,
        *,
        content: str,
        elapsed_seconds: int | None,
        agent,
    ) -> dict:
        text_content = content.strip()
        if not text_content:
            raise AppError(400, "VALIDATION_ERROR", "回答内容不能为空")

        # Phase 1: Read consistent snapshot without holding DB locks across LLM calls.
        with self.engine.connect() as db:
            session_row = dict(self._get_owned_session(db, student_id, session_id))
            if session_row["status"] != "in_progress":
                raise AppError(409, "INTERVIEW_FINISHED", "该场面试已结束，无法继续发送回答")
            phase = session_row["phase"]
            current_order = int(session_row["current_order"])
            target_total = int(session_row["question_count"])
            student_intro = db.scalar(
                select(imsg.content)
                .where(imsg.session_id == session_id, imsg.message_type == "intro_answer")
                .limit(1)
            )
            asked_ids = list(
                db.scalars(select(iitem.question_id).where(iitem.session_id == session_id)).all()
            )
            if phase == "intro":
                target_item = None
                candidates = _select_candidate_pool(
                    db,
                    subject_id=session_row["subject_id"],
                    difficulty=session_row["difficulty"],
                    excluded_ids=asked_ids,
                    context_text=text_content,
                )
                if not candidates:
                    raise AppError(
                        409,
                        "EMPTY_INTERVIEW_BANK",
                        "该方向暂无已上架面试题，请待题库补充后再试",
                    )
                next_candidates = []
            else:
                row = (
                    db.execute(
                        select(m.interview_session_item).where(
                            iitem.session_id == session_id,
                            iitem.question_order == current_order,
                        )
                    )
                    .mappings()
                    .first()
                )
                if not row:
                    raise AppError(409, "INTERVIEW_STATE_CHANGED", "当前面试题目不存在，请刷新重试")
                target_item = dict(row)
                candidates = []
                context_parts = [
                    student_intro or "",
                    target_item["prompt_snapshot"],
                    target_item.get("initial_answer") or "",
                    text_content,
                ]
                next_candidates = (
                    _select_candidate_pool(
                        db,
                        subject_id=session_row["subject_id"],
                        difficulty=session_row["difficulty"],
                        excluded_ids=asked_ids,
                        context_text="\n".join(context_parts),
                    )
                    if current_order < target_total
                    else []
                )

        # Phase 2: External LLM call outside DB transaction (no scoring during live interview).
        if phase == "intro":
            ai_result = agent.select_first_question(
                subject_name=session_row["subject_name_snapshot"],
                difficulty=session_row["difficulty"],
                student_intro=text_content,
                candidates=candidates,
            )
        elif phase in {"question", "followup"}:
            followups = _extract_followups(target_item)
            current_followup_count = int(target_item.get("followup_count") or len(followups))
            preview_item = dict(target_item)
            if phase == "question":
                preview_item["initial_answer"] = text_content
                preview_item["followups_json"] = followups
            else:
                updated_fu = [dict(f) for f in followups]
                if updated_fu:
                    updated_fu[-1]["answer"] = text_content
                preview_item["followups_json"] = updated_fu

            allow_followup = current_followup_count < MAX_FOLLOWUPS_PER_QUESTION
            ai_result = agent.decide_next_step(
                subject_name=session_row["subject_name_snapshot"],
                difficulty=session_row["difficulty"],
                student_intro=student_intro,
                current_item=preview_item,
                allow_followup=allow_followup,
                followup_count=current_followup_count,
                max_followups=MAX_FOLLOWUPS_PER_QUESTION,
                next_candidates=next_candidates,
            )
        else:
            raise AppError(409, "INTERVIEW_FINISHED", "该场面试已结束")

        # Phase 3: Short write transaction with row-level lock & optimistic state recheck.
        now = utc_now()
        new_elapsed = max(int(session_row["elapsed_seconds"]), int(elapsed_seconds or 0))
        need_finalize = False
        new_message_ids: list[int] = []

        with self.engine.begin() as db:
            locked = self._get_owned_session(db, student_id, session_id, lock=True)
            if (
                locked["status"] != "in_progress"
                or locked["phase"] != phase
                or int(locked["current_order"]) != current_order
            ):
                raise AppError(
                    409,
                    "INTERVIEW_STATE_CHANGED",
                    "面试状态已更新，请刷新页面后继续",
                )
            new_elapsed = max(int(locked["elapsed_seconds"]), new_elapsed)
            locked_asked_ids = list(
                db.scalars(select(iitem.question_id).where(iitem.session_id == session_id)).all()
            )

            if phase == "intro":
                chosen = _fetch_live_candidate(
                    db,
                    locked["subject_id"],
                    ai_result.get("question_id"),
                    locked_asked_ids,
                )
                if not chosen:
                    raise AppError(
                        409,
                        "EMPTY_INTERVIEW_BANK",
                        "该方向已上架面试题不足，请返回重新配置",
                    )
                msg_user = db.execute(
                    insert(m.interview_message).values(
                        session_id=session_id,
                        item_order=None,
                        role="user",
                        message_type="intro_answer",
                        content=text_content,
                        score=None,
                        created_at=now,
                    )
                ).inserted_primary_key[0]
                db.execute(
                    insert(m.interview_session_item).values(
                        session_id=session_id,
                        question_id=chosen["id"],
                        question_order=1,
                        prompt_snapshot=chosen["prompt"],
                        reference_answer_snapshot=chosen["reference_answer"],
                        topic_snapshot=chosen["topic"],
                        difficulty_snapshot=chosen["difficulty"],
                        status="asking",
                        followup_count=0,
                        followups_json=[],
                        asked_at=now,
                    )
                )
                msg_ai = db.execute(
                    insert(m.interview_message).values(
                        session_id=session_id,
                        item_order=1,
                        role="ai",
                        message_type="question",
                        content=_question_prompt_text(
                            1,
                            int(locked["question_count"]),
                            chosen["prompt"],
                            lead=ai_result["reply"],
                        ),
                        score=None,
                        created_at=now,
                    )
                ).inserted_primary_key[0]
                new_message_ids.extend([msg_user, msg_ai])
                db.execute(
                    update(m.interview_session)
                    .where(ises.id == session_id)
                    .values(
                        phase="question",
                        current_order=1,
                        elapsed_seconds=new_elapsed,
                        updated_at=now,
                    )
                )
            elif ai_result["action"] == "followup":
                followups = _extract_followups(target_item)
                if phase == "question":
                    initial_answer = text_content
                else:
                    initial_answer = target_item.get("initial_answer") or ""
                    if followups:
                        followups[-1]["answer"] = text_content
                new_round = len(followups) + 1
                followups.append({"question": ai_result["followup_question"], "answer": None})
                user_msg_type = "followup_answer" if phase == "followup" else "answer"

                msg_user = db.execute(
                    insert(m.interview_message).values(
                        session_id=session_id,
                        item_order=current_order,
                        role="user",
                        message_type=user_msg_type,
                        content=text_content,
                        score=None,
                        created_at=now,
                    )
                ).inserted_primary_key[0]
                msg_ai = db.execute(
                    insert(m.interview_message).values(
                        session_id=session_id,
                        item_order=current_order,
                        role="ai",
                        message_type="followup_question",
                        content=_followup_prompt_text(
                            new_round, ai_result["comment"], ai_result["followup_question"]
                        ),
                        score=None,
                        created_at=now,
                    )
                ).inserted_primary_key[0]
                new_message_ids.extend([msg_user, msg_ai])

                item_updates = {
                    "status": "followup",
                    "initial_answer": initial_answer,
                    "followup_count": new_round,
                    "followups_json": followups,
                }
                if new_round == 1:
                    item_updates["followup_question"] = ai_result["followup_question"]
                elif len(followups) >= 1 and followups[0].get("answer"):
                    item_updates["followup_answer"] = followups[0]["answer"]

                db.execute(
                    update(m.interview_session_item)
                    .where(iitem.id == target_item["id"])
                    .values(**item_updates)
                )
                db.execute(
                    update(m.interview_session)
                    .where(ises.id == session_id)
                    .values(phase="followup", elapsed_seconds=new_elapsed, updated_at=now)
                )
            else:
                # Finish current main question without scoring; move on or finalize.
                followups = _extract_followups(target_item)
                user_msg_type = "followup_answer" if phase == "followup" else "answer"
                item_updates = {
                    "status": "answered",
                    "answered_at": now,
                }
                if phase == "question":
                    item_updates["initial_answer"] = text_content
                else:
                    if followups:
                        followups[-1]["answer"] = text_content
                        item_updates["followups_json"] = followups
                        if followups[0].get("answer"):
                            item_updates["followup_answer"] = followups[0]["answer"]

                msg_user = db.execute(
                    insert(m.interview_message).values(
                        session_id=session_id,
                        item_order=current_order,
                        role="user",
                        message_type=user_msg_type,
                        content=text_content,
                        score=None,
                        created_at=now,
                    )
                ).inserted_primary_key[0]
                new_message_ids.append(msg_user)

                db.execute(
                    update(m.interview_session_item)
                    .where(iitem.id == target_item["id"])
                    .values(**item_updates)
                )

                answered_total = int(
                    db.scalar(
                        select(func.count())
                        .select_from(m.interview_session_item)
                        .where(iitem.session_id == session_id, iitem.status == "answered")
                    )
                    or 0
                )

                next_chosen = None
                if current_order < int(locked["question_count"]):
                    next_chosen = _fetch_live_candidate(
                        db,
                        locked["subject_id"],
                        ai_result.get("next_question_id"),
                        locked_asked_ids,
                    )

                if next_chosen:
                    next_order = current_order + 1
                    db.execute(
                        insert(m.interview_session_item).values(
                            session_id=session_id,
                            question_id=next_chosen["id"],
                            question_order=next_order,
                            prompt_snapshot=next_chosen["prompt"],
                            reference_answer_snapshot=next_chosen["reference_answer"],
                            topic_snapshot=next_chosen["topic"],
                            difficulty_snapshot=next_chosen["difficulty"],
                            status="asking",
                            followup_count=0,
                            followups_json=[],
                            asked_at=now,
                        )
                    )
                    msg_next = db.execute(
                        insert(m.interview_message).values(
                            session_id=session_id,
                            item_order=next_order,
                            role="ai",
                            message_type="question",
                            content=_question_prompt_text(
                                next_order,
                                int(locked["question_count"]),
                                next_chosen["prompt"],
                                lead=ai_result.get("comment"),
                            ),
                            score=None,
                            created_at=now,
                        )
                    ).inserted_primary_key[0]
                    new_message_ids.append(msg_next)
                    db.execute(
                        update(m.interview_session)
                        .where(ises.id == session_id)
                        .values(
                            phase="question",
                            current_order=next_order,
                            answered_count=answered_total,
                            elapsed_seconds=new_elapsed,
                            updated_at=now,
                        )
                    )
                else:
                    # All questions answered (or bank exhausted early) -> unified post-scoring.
                    db.execute(
                        update(m.interview_session)
                        .where(ises.id == session_id)
                        .values(
                            question_count=max(answered_total, 1),
                            answered_count=answered_total,
                            elapsed_seconds=new_elapsed,
                            updated_at=now,
                        )
                    )
                    need_finalize = True

        if need_finalize:
            final_msg_ids = self._finalize_with_unified_scoring(
                student_id,
                session_id,
                elapsed_seconds=new_elapsed,
                agent=agent,
            )
            new_message_ids.extend(final_msg_ids)

        detail = self.get_session_detail(student_id, session_id)
        id_set = set(new_message_ids)
        detail["new_messages"] = [msg for msg in detail["messages"] if msg["id"] in id_set]
        detail["completed"] = detail["session"]["status"] == "completed"
        return detail

    def finish_session(
        self,
        student_id: int,
        session_id: int,
        *,
        elapsed_seconds: int | None,
        agent,
    ) -> dict:
        with self.engine.connect() as db:
            session_row = dict(self._get_owned_session(db, student_id, session_id))
            if session_row["status"] == "completed":
                return {"session": _serialize_session(session_row), "report_ready": True}
            if session_row["status"] == "abandoned":
                return {"session": _serialize_session(session_row), "report_ready": False}
            items = [
                dict(r)
                for r in db.execute(
                    select(m.interview_session_item)
                    .where(iitem.session_id == session_id)
                    .order_by(iitem.question_order)
                )
                .mappings()
                .all()
            ]

        gradable = [
            item
            for item in items
            if item["status"] in {"answered", "followup"} and (item.get("initial_answer") or "")
        ]
        new_elapsed = max(int(session_row["elapsed_seconds"]), int(elapsed_seconds or 0))
        now = utc_now()

        if not gradable:
            with self.engine.begin() as db:
                locked = self._get_owned_session(db, student_id, session_id, lock=True)
                if locked["status"] == "in_progress":
                    db.execute(
                        update(m.interview_session_item)
                        .where(
                            iitem.session_id == session_id,
                            iitem.status.in_(["pending", "asking", "followup"]),
                        )
                        .values(status="skipped")
                    )
                    db.execute(
                        update(m.interview_session)
                        .where(ises.id == session_id)
                        .values(
                            status="abandoned",
                            elapsed_seconds=max(int(locked["elapsed_seconds"]), new_elapsed),
                            updated_at=now,
                        )
                    )
                updated = self._get_owned_session(db, student_id, session_id)
            return {"session": _serialize_session(updated), "report_ready": False}

        self._finalize_with_unified_scoring(
            student_id,
            session_id,
            elapsed_seconds=new_elapsed,
            agent=agent,
        )
        with self.engine.connect() as db:
            updated = self._get_owned_session(db, student_id, session_id)
        return {
            "session": _serialize_session(updated),
            "report_ready": updated["status"] == "completed",
        }

    def abandon_session(self, student_id: int, session_id: int) -> dict:
        now = utc_now()
        with self.engine.begin() as db:
            locked = self._get_owned_session(db, student_id, session_id, lock=True)
            if locked["status"] != "in_progress":
                return _serialize_session(locked)
            db.execute(
                update(m.interview_session_item)
                .where(
                    iitem.session_id == session_id,
                    iitem.status.in_(["pending", "asking", "followup"]),
                )
                .values(status="skipped")
            )
            db.execute(
                update(m.interview_session)
                .where(ises.id == session_id)
                .values(status="abandoned", updated_at=now)
            )
            updated = self._get_owned_session(db, student_id, session_id)
        return _serialize_session(updated)

    def sync_progress(self, student_id: int, session_id: int, elapsed_seconds: int) -> dict:
        now = utc_now()
        with self.engine.begin() as db:
            locked = self._get_owned_session(db, student_id, session_id, lock=True)
            if locked["status"] == "in_progress" and elapsed_seconds > int(
                locked["elapsed_seconds"]
            ):
                db.execute(
                    update(m.interview_session)
                    .where(ises.id == session_id)
                    .values(elapsed_seconds=elapsed_seconds, updated_at=now)
                )
                return {"elapsed_seconds": elapsed_seconds}
            return {"elapsed_seconds": int(locked["elapsed_seconds"])}

    def list_history(
        self,
        student_id: int,
        *,
        status: str | None,
        subject_id: int | None,
        page: int,
        page_size: int,
    ) -> dict:
        with self.engine.connect() as db:
            stats_row = (
                db.execute(
                    select(
                        func.count().label("total_count"),
                        func.avg(ises.total_score).label("avg_score"),
                        func.max(ises.total_score).label("best_score"),
                        func.coalesce(func.sum(ises.elapsed_seconds), 0).label(
                            "total_duration_seconds"
                        ),
                    ).where(ises.student_id == student_id, ises.status == "completed")
                )
                .mappings()
                .one()
            )

            filters = [ises.student_id == student_id]
            if status:
                filters.append(ises.status == status)
            if subject_id:
                filters.append(ises.subject_id == subject_id)

            query = select(m.interview_session).where(*filters).order_by(ises.id.desc())
            total = int(db.scalar(select(func.count()).select_from(query.subquery())) or 0)
            offset = (page - 1) * page_size
            rows = db.execute(query.offset(offset).limit(page_size)).mappings().all()

        result = pagination([_serialize_session(r) for r in rows], total, page, page_size)
        result["stats"] = {
            "total_count": int(stats_row["total_count"] or 0),
            "avg_score": (
                round(float(stats_row["avg_score"]), 1)
                if stats_row["avg_score"] is not None
                else None
            ),
            "best_score": (
                int(stats_row["best_score"]) if stats_row["best_score"] is not None else None
            ),
            "total_duration_seconds": int(stats_row["total_duration_seconds"] or 0),
        }
        return result

    def get_report(self, student_id: int, session_id: int) -> dict:
        with self.engine.connect() as db:
            session_row = dict(self._get_owned_session(db, student_id, session_id))
            if session_row["status"] != "completed":
                raise AppError(409, "REPORT_NOT_READY", "该场面试尚未完成，暂无评估报告")
            items = [
                dict(r)
                for r in db.execute(
                    select(m.interview_session_item)
                    .where(iitem.session_id == session_id)
                    .order_by(iitem.question_order)
                )
                .mappings()
                .all()
            ]
            messages = [
                dict(r)
                for r in db.execute(
                    select(m.interview_message)
                    .where(imsg.session_id == session_id)
                    .order_by(imsg.id)
                )
                .mappings()
                .all()
            ]
            trend = _load_trend(db, session_row)

        report = session_row.get("report_json") or build_fallback_report(
            subject_name=session_row["subject_name_snapshot"],
            difficulty=session_row["difficulty"],
            total_score=int(session_row["total_score"] or 0),
            accuracy_rate=int(session_row["accuracy_rate"] or 0),
            items=items,
        )
        return {
            "session": _serialize_session(session_row),
            "trend": trend,
            "report": report,
            "items": [_serialize_item_for_live(item, reveal_all=True) for item in items],
            "messages": [_serialize_message(msg) for msg in messages],
        }

    def export_report_pdf(self, student_id: int, session_id: int) -> tuple[bytes, str]:
        with self.engine.connect() as db:
            session_row = dict(self._get_owned_session(db, student_id, session_id))
            if session_row["status"] != "completed":
                raise AppError(409, "REPORT_NOT_READY", "该场面试尚未完成，暂无法导出报告")
            items = [
                dict(r)
                for r in db.execute(
                    select(m.interview_session_item)
                    .where(iitem.session_id == session_id)
                    .order_by(iitem.question_order)
                )
                .mappings()
                .all()
            ]
            messages = [
                dict(r)
                for r in db.execute(
                    select(m.interview_message)
                    .where(imsg.session_id == session_id)
                    .order_by(imsg.id)
                )
                .mappings()
                .all()
            ]
            trend = _load_trend(db, session_row)

        report = session_row.get("report_json") or build_fallback_report(
            subject_name=session_row["subject_name_snapshot"],
            difficulty=session_row["difficulty"],
            total_score=int(session_row["total_score"] or 0),
            accuracy_rate=int(session_row["accuracy_rate"] or 0),
            items=items,
        )
        pdf_bytes = build_interview_report_pdf(
            session=session_row,
            trend=trend,
            report=report,
            items=items,
            messages=messages,
        )
        filename = f"ai-interview-report-{session_id}.pdf"
        return pdf_bytes, filename
