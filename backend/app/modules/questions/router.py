from datetime import timezone
from typing import Annotated
from urllib.parse import unquote

from fastapi import APIRouter, Depends, Path, Query, Request
from starlette.concurrency import run_in_threadpool

from app.common.errors import AppError
from app.common.responses import respond
from app.modules.admin_auth.router import context
from app.modules.questions import importer
from app.modules.questions.schemas import (
    Difficulty,
    ImportConfirm,
    Input,
    QuestionEdit,
    QuestionInput,
    QuestionStatus,
    QuestionType,
)
from app.modules.questions.service import QuestionService, stage_options
from app.modules.system.router import guard

router = APIRouter(prefix="/api/v1/admin", tags=["题库管理"])
QuestionId = Annotated[int, Path(gt=0, le=2**63 - 1)]


def service(request):
    return QuestionService(request.app.state.connections.engine)


@router.get("/questions")
def listing(
    request: Request,
    subject_id: int | None = Query(None, gt=0, le=2**63 - 1),
    stage_id: int | None = Query(None, gt=0, le=2**63 - 1),
    keyword: str = Query("", max_length=255),
    question_type: QuestionType | None = None,
    difficulty: Difficulty | None = None,
    status: QuestionStatus | None = None,
    deleted: bool = False,
    page: int = Query(1, ge=1, le=2**31 - 1),
    page_size: int = Query(20, ge=1, le=100),
    actor=Depends(guard("question:view")),
):
    filters = dict(
        subject_id=subject_id,
        stage_id=stage_id,
        keyword=keyword.strip(),
        question_type=question_type,
        difficulty=difficulty,
        status=status,
    )
    return respond(request, service(request).listing(filters, deleted, page, page_size))


@router.get("/question-options")
def selection(request: Request, actor=Depends(guard("question:view"))):
    with service(request).engine.connect() as db:
        return respond(request, {"stages": stage_options(db)})


@router.get("/questions/{question_id}")
def detail(request: Request, question_id: QuestionId, actor=Depends(guard("question:view"))):
    return respond(request, service(request).detail(question_id))


@router.post("/questions")
def create(body: QuestionInput, request: Request, actor=Depends(guard("question:create"))):
    return respond(
        request, service(request).create(body.model_dump(), actor, context(request)), status=201
    )


@router.patch("/questions/{question_id}")
def edit(
    question_id: QuestionId,
    body: QuestionEdit,
    request: Request,
    actor=Depends(guard("question:edit")),
):
    values = body.model_dump(exclude_unset=True, exclude={"expected_updated_at"})
    if not values or any(
        field in values and values[field] is None for field in ("prompt", "difficulty", "options")
    ):
        raise AppError(400, "VALIDATION_ERROR", "修改内容不能为空")
    expected = body.expected_updated_at
    if expected is not None:
        expected = expected.astimezone(timezone.utc).replace(tzinfo=None)
    return respond(
        request, service(request).edit(question_id, values, expected, actor, context(request))
    )


@router.post("/questions/{question_id}/publications")
def publish(
    question_id: QuestionId, body: Input, request: Request, actor=Depends(guard("question:review"))
):
    return respond(
        request, service(request).publication(question_id, True, actor, context(request))
    )


@router.delete("/questions/{question_id}/publication")
def unpublish(question_id: QuestionId, request: Request, actor=Depends(guard("question:review"))):
    return respond(
        request, service(request).publication(question_id, False, actor, context(request))
    )


@router.delete("/questions/{question_id}")
def remove(question_id: QuestionId, request: Request, actor=Depends(guard("question:delete"))):
    service(request).remove(question_id, actor, context(request))
    return respond(request)


@router.post("/questions/{question_id}/restorations")
def restore(
    question_id: QuestionId, body: Input, request: Request, actor=Depends(guard("question:delete"))
):
    return respond(request, service(request).restore(question_id, actor, context(request)))


@router.post("/question-import-previews")
async def preview(request: Request, actor=Depends(guard("question:import"))):
    filename = unquote(request.headers.get("x-file-name", ""))
    if (
        len(filename) > 255
        or not filename.lower().endswith(".xlsx")
        or any(char in filename for char in "/\\\r\n\x00")
    ):
        raise AppError(400, "INVALID_EXCEL", "请选择有效的 .xlsx 文件")
    content = bytearray()
    async for chunk in request.stream():
        if len(content) + len(chunk) > 5 * 1024 * 1024:
            raise AppError(400, "INVALID_EXCEL", "Excel文件不能超过5MB")
        content.extend(chunk)
    data = await run_in_threadpool(
        importer.preview, service(request).engine, actor["admin_user_id"], bytes(content), filename
    )
    return respond(request, data)


@router.post("/question-imports")
def confirm(body: ImportConfirm, request: Request, actor=Depends(guard("question:import"))):
    return respond(
        request,
        importer.confirm(service(request).engine, actor, context(request), body.preview_token),
    )
