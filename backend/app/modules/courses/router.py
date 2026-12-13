from datetime import datetime, timezone

from fastapi import APIRouter, Depends, Path, Query, Request
from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.common.errors import AppError
from app.common.responses import respond
from app.modules.admin_auth.router import context
from app.modules.courses.service import CourseService
from app.modules.system.router import guard

router = APIRouter(prefix="/api/v1/admin", tags=["B站课程库"])


class CourseInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    stage_id: int | None = Field(None, gt=0)
    title: str | None = Field(None, min_length=1, max_length=255)
    course_url: str | None = Field(None, max_length=2048)
    total_episodes: int | None = Field(None, gt=0, le=100000)
    status: str | None = Field(None, pattern=r"^(published|unpublished)$")
    cover_url: str | None = Field(None, max_length=2048)
    description: str | None = Field(None, max_length=5000)
    duration_minutes: int | None = Field(None, ge=0, le=10000000)
    subject_ids: list[int] | None = Field(None, max_length=100)
    expected_updated_at: datetime | None = None

    @field_validator("title")
    @classmethod
    def title_valid(cls, value):
        if value is not None and not value.strip():
            raise ValueError("课程名称不能为空")
        return value.strip() if value else value

    @field_validator("course_url", "cover_url")
    @classmethod
    def url_valid(cls, value):
        if value and not value.startswith(("https://", "http://")):
            raise ValueError("链接须为HTTP或HTTPS")
        return value


def svc(request):
    return CourseService(request.app.state.connections.engine)


def payload(body, create):
    values = body.model_dump(exclude_unset=True)
    if not create and "stage_id" in values:
        raise AppError(400, "VALIDATION_ERROR", "课程归属阶段不可修改")
    if create and any(
        not values.get(k) for k in ["stage_id", "title", "course_url", "total_episodes", "status"]
    ):
        raise AppError(400, "VALIDATION_ERROR", "缺少必填字段")
    for key in ["title", "course_url", "total_episodes", "status", "subject_ids"]:
        if key in values and values[key] is None:
            raise AppError(400, "VALIDATION_ERROR", key + "不可为空")
    stamp = values.pop("expected_updated_at", None)
    if stamp:
        if not stamp.tzinfo:
            raise AppError(400, "VALIDATION_ERROR", "时间须带时区")
        values["expected_updated_at"] = stamp.astimezone(timezone.utc).replace(tzinfo=None)
    if not set(values) - {"expected_updated_at"}:
        raise AppError(400, "VALIDATION_ERROR", "没有修改内容")
    return values


@router.get("/courses")
def listing(
    request: Request,
    keyword: str = Query("", max_length=255),
    subject_id: int | None = Query(None, gt=0),
    stage_id: int | None = Query(None, gt=0),
    status: str | None = Query(None, pattern=r"^(published|unpublished)$"),
    deleted: bool = False,
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    actor=Depends(guard("course:view")),
):
    return respond(
        request,
        svc(request).listing(keyword, subject_id, stage_id, status, deleted, page, page_size),
    )


@router.get("/course-options")
def options(request: Request, actor=Depends(guard("course:view"))):
    return respond(request, svc(request).options())


@router.post("/courses")
def create(body: CourseInput, request: Request, actor=Depends(guard("course:create"))):
    return respond(
        request, svc(request).save(actor, context(request), payload(body, True)), status=201
    )


@router.patch("/courses/{course_id}")
def edit(
    body: CourseInput,
    request: Request,
    course_id: int = Path(gt=0),
    actor=Depends(guard("course:edit")),
):
    return respond(
        request, svc(request).save(actor, context(request), payload(body, False), course_id)
    )


@router.get("/courses/{course_id}/deletion-impact")
def impact(request: Request, course_id: int = Path(gt=0), actor=Depends(guard("course:delete"))):
    return respond(request, svc(request).impact(course_id))


@router.delete("/courses/{course_id}")
def remove(request: Request, course_id: int = Path(gt=0), actor=Depends(guard("course:delete"))):
    svc(request).remove(actor, context(request), course_id)
    return respond(request)


@router.post("/courses/{course_id}/restorations")
def restore(request: Request, course_id: int = Path(gt=0), actor=Depends(guard("course:delete"))):
    return respond(request, svc(request).restore(actor, context(request), course_id))


class ConfirmInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    preview_token: str = Field(min_length=20, max_length=128)


@router.post("/course-import-previews")
async def preview(request: Request, actor=Depends(guard("course:create"))):
    from urllib.parse import unquote

    from starlette.concurrency import run_in_threadpool

    from app.modules.courses.importer import prepare, save_preview

    if unquote(request.headers.get("x-file-name", "")) != "B站-课程数据文件.xlsx":
        raise AppError(400, "INVALID_EXCEL", "请选择B站-课程数据文件.xlsx")
    content = bytearray()
    async for chunk in request.stream():
        content.extend(chunk)
        if len(content) > 5 * 1024 * 1024:
            raise AppError(400, "INVALID_EXCEL", "文件不能超过5MB")
    rows = await run_in_threadpool(prepare, request.app.state.connections.engine, bytes(content))
    token = save_preview(actor["admin_user_id"], rows)
    return respond(
        request,
        {
            "preview_token": token,
            "expires_in": 1800,
            "rows": rows,
            "ready_count": sum(r["state"] == "ready" for r in rows),
            "duplicate_count": sum(r["state"] == "duplicate" for r in rows),
            "invalid_count": sum(r["state"] == "invalid" for r in rows),
        },
    )


@router.post("/course-imports")
def import_courses(body: ConfirmInput, request: Request, actor=Depends(guard("course:create"))):
    from app.modules.courses.importer import confirm

    return respond(
        request,
        confirm(request.app.state.connections.engine, actor, context(request), body.preview_token),
    )
