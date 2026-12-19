"""学员端学习路线与课程分集进度。"""

from typing import Annotated

from fastapi import APIRouter, Depends, Path, Query, Request
from pydantic import BaseModel, ConfigDict, StrictBool
from sqlalchemy import and_, case, func, insert, literal, or_, select, update

from app.common.errors import AppError
from app.common.responses import respond
from app.infrastructure.models import student_episode_completion as marks
from app.modules.admin_auth.security import utc_now
from app.modules.portal.auth import check_origin, cookie
from app.modules.portal.auth_service import lookup
from app.modules.routes.service import (
    course_source,
    courses,
    memberships,
    pagination,
    published,
    routes,
    stages,
    subjects,
)

router = APIRouter(
    prefix="/api/v1/portal", tags=["学员学习路线"], dependencies=[Depends(check_origin)]
)
Identifier = Annotated[int, Path(gt=0, le=2**63 - 1)]
Page = Annotated[int, Query(ge=1, le=2**31 - 1)]
PageSize = Annotated[int, Query(ge=1, le=100)]

s, r, rc, c, e = subjects.c, routes.c, memberships.c, courses.c, marks.c
enabled = and_(r.is_enabled == 1, r.deleted_at.is_(None))
route_query = (
    select(
        r.id,
        r.subject_id,
        r.name,
        r.description,
        r.target_audience,
        r.education_requirement,
        literal(True).label("is_enabled"),
    )
    .select_from(routes.join(subjects, s.id == r.subject_id))
    .where(enabled, s.deleted_at.is_(None))
)
course_query = (
    select(
        c.id,
        c.stage_id,
        c.title,
        c.course_url,
        c.total_episodes,
        c.status,
        c.cover_url,
        c.duration_minutes,
        # 历史导入程序将文件名、行号等内部记录写入课程描述。
        case(
            (or_(c.description.contains("导入来源"), c.description.contains("Excel导入")), None),
            else_=c.description,
        ).label("description"),
        stages.c.name.label("stage_name"),
        s.name.label("subject_name"),
    )
    .select_from(course_source)
    .where(published)
)


class EpisodeChange(BaseModel):
    model_config = ConfigDict(extra="forbid")
    completed: StrictBool


def required(db, query, message):
    row = db.execute(query).mappings().first()
    if not row:
        raise AppError(404, "NOT_FOUND", message)
    return dict(row)


@router.get("/subjects")
def catalog(request: Request, page: Page = 1, page_size: PageSize = 20):
    # 课程由路线引用，跨路线去重后按路线所属学科统计。
    totals = (
        select(
            r.subject_id,
            func.count(r.id.distinct()).label("route_count"),
            func.count(c.id.distinct()).label("course_count"),
        )
        .select_from(
            routes.outerjoin(
                memberships, and_(rc.route_id == r.id, rc.deleted_at.is_(None))
            ).outerjoin(course_source, and_(c.id == rc.course_id, published))
        )
        .where(enabled)
        .group_by(r.subject_id)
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
            func.coalesce(totals.c.route_count, 0).label("route_count"),
            func.coalesce(totals.c.course_count, 0).label("course_count"),
        )
        .outerjoin(totals, totals.c.subject_id == s.id)
        .where(s.deleted_at.is_(None))
    )
    with request.app.state.connections.engine.connect() as db:
        return respond(request, pagination(db, query, (s.sort_order, s.id), page, page_size))


@router.get("/subjects/{subject_id}/routes")
def subject_routes(
    request: Request, subject_id: Identifier, page: Page = 1, page_size: PageSize = 20
):
    with request.app.state.connections.engine.connect() as db:
        required(db, select(s.id).where(s.id == subject_id, s.deleted_at.is_(None)), "学科不存在")
        listing = pagination(
            db, route_query.where(r.subject_id == subject_id), (r.id,), page, page_size
        )
        return respond(request, listing)


def student_for_preview(db, request):
    token = cookie(request)
    if not token:
        return None
    try:
        account, _ = lookup(db, token)
        return account["id"]
    except AppError as exc:
        if exc.status != 401:
            raise
        return None


@router.get("/routes/{route_id}")
def route_detail(request: Request, route_id: Identifier):
    with request.app.state.connections.engine.connect() as db:
        route = required(db, route_query.where(r.id == route_id), "路线不存在或已停用")
        student_id = student_for_preview(db, request)
        query = (
            course_query.join(memberships, rc.course_id == c.id)
            .where(rc.route_id == route_id, rc.deleted_at.is_(None))
            .order_by(rc.sort_order)
        )
        items = [dict(row) for row in db.execute(query).mappings()]
        if student_id and items:
            # 批量汇总当前学员的进度，展开课程再读取具体分集。
            counts = dict(
                db.execute(
                    select(e.course_id, func.count())
                    .select_from(marks.join(courses, e.course_id == c.id))
                    .where(
                        e.student_id == student_id,
                        e.course_id.in_([item["id"] for item in items]),
                        e.revoked_at.is_(None),
                        e.episode_number <= c.total_episodes,
                    )
                    .group_by(e.course_id)
                ).all()
            )
            for item in items:
                item["completed_count"] = counts.get(item["id"], 0)
        return respond(request, dict(route=route, courses=items))


@router.get("/courses/{course_id}")
def course_detail(request: Request, course_id: Identifier):
    with request.app.state.connections.engine.connect() as db:
        return respond(
            request, required(db, course_query.where(c.id == course_id), "课程不存在或已下架")
        )


def progress(db, student_id, course_id, total, *, writing=False):
    numbers = (
        select(e.episode_number)
        .where(
            e.student_id == student_id,
            e.course_id == course_id,
            e.revoked_at.is_(None),
            e.episode_number <= total,
        )
        .order_by(e.episode_number)
    )
    # 写事务可能在校验会话时已建立快照，使用当前读返回并发提交后的结果。
    completed = db.execute(numbers.with_for_update() if writing else numbers).scalars().all()
    return dict(
        course_id=course_id,
        total_episodes=total,
        completed_numbers=list(completed),
        completed_count=len(completed),
        is_completed=len(completed) == total,
    )


@router.get("/courses/{course_id}/episodes")
def episodes(request: Request, course_id: Identifier):
    with request.app.state.connections.engine.connect() as db:
        account, _ = lookup(db, cookie(request))
        course = required(db, course_query.where(c.id == course_id), "课程不存在或已下架")
        return respond(request, progress(db, account["id"], course_id, course["total_episodes"]))


@router.put("/courses/{course_id}/episodes/{episode_number}")
def set_episode(
    request: Request,
    course_id: Identifier,
    episode_number: Annotated[int, Path(gt=0, le=2**31 - 1)],
    body: EpisodeChange,
):
    with request.app.state.connections.engine.begin() as db:
        account, _ = lookup(db, cookie(request), writing=True)
        course = required(
            db,
            course_query.where(c.id == course_id).with_for_update(read=True),
            "课程不存在或已下架",
        )
        total = course["total_episodes"]
        if episode_number > total:
            raise AppError(400, "VALIDATION_ERROR", "分集超出当前课程范围，请刷新后重试")
        key = dict(student_id=account["id"], course_id=course_id, episode_number=episode_number)
        # 已持有学员行锁。同一分集重复提交不改变首次完成或撤销时间。
        mark = db.execute(select(e.id, e.revoked_at).filter_by(**key).with_for_update()).first()
        if body.completed and mark is None:
            db.execute(insert(marks).values(**key, completed_at=utc_now()))
        elif mark and body.completed != (mark.revoked_at is None):
            values = (
                dict(completed_at=utc_now(), revoked_at=None)
                if body.completed
                else dict(revoked_at=utc_now())
            )
            db.execute(update(marks).where(e.id == mark.id).values(**values))
        result = progress(db, account["id"], course_id, total, writing=True)
    return respond(request, result)
