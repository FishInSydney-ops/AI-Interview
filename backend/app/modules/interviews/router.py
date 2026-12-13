from typing import Annotated
from urllib.parse import unquote

from fastapi import APIRouter, Depends, Path, Query, Request
from starlette.concurrency import run_in_threadpool

from app.common.errors import AppError
from app.common.responses import respond
from app.modules.admin_auth.router import context
from app.modules.interviews import importer
from app.modules.interviews.schemas import Confirm, Edit, Manual
from app.modules.interviews.service import InterviewService, detail
from app.modules.questions.schemas import Difficulty, Input, QuestionStatus
from app.modules.system.router import guard
from app.modules.system.service import require

router = APIRouter(prefix="/api/v1/admin", tags=["面试题库管理"])
QuestionId = Annotated[int, Path(gt=0, le=2**63 - 1)]
SubjectId = Annotated[int, Query(gt=0, le=2**63 - 1)]


def service(request):
    return InterviewService(request.app.state.connections.engine)


@router.get("/interview-options")
def options(request: Request, subject_id: SubjectId | None = None, actor=Depends(guard("kb:view"))):
    return respond(
        request, service(request).options(subject_id, request.app.state.settings.interview_topics)
    )


@router.get("/interview-questions")
def listing(
    request: Request,
    subject_id: SubjectId | None = None,
    keyword: str = Query("", max_length=255),
    topic: str = Query("", max_length=128),
    unclassified: bool = False,
    difficulty: Difficulty | None = None,
    status: QuestionStatus | None = None,
    search: bool = False,
    page: int = Query(1, ge=1, le=2**31 - 1),
    page_size: int = Query(20, ge=1, le=100),
    actor=Depends(guard("kb:view")),
):
    if search:
        require(actor, "kb:search")
        status = "published"
    if topic and unclassified:
        raise AppError(400, "VALIDATION_ERROR", "主题与只看未分类不能同时筛选")
    filters = dict(
        subject_id=subject_id,
        keyword=keyword,
        topic=topic,
        unclassified=unclassified,
        difficulty=difficulty,
        status=status,
    )
    return respond(request, service(request).listing(filters, page, page_size, search))


@router.get("/interview-questions/{question_id}")
def show(request: Request, question_id: QuestionId, actor=Depends(guard("kb:view"))):
    with service(request).engine.connect() as db:
        return respond(request, detail(db, question_id))


@router.post("/interview-questions")
def create(request: Request, body: Manual, actor=Depends(guard("kb:upload"))):
    return respond(request, service(request).create(body, actor, context(request)), status=201)


@router.patch("/interview-questions/{question_id}")
def edit(request: Request, question_id: QuestionId, body: Edit, actor=Depends(guard("kb:edit"))):
    return respond(
        request, service(request).change(question_id, "edit", actor, context(request), body)
    )


@router.post("/interview-questions/{question_id}/publications")
def publish(
    request: Request, question_id: QuestionId, body: Input, actor=Depends(guard("kb:edit"))
):
    return respond(
        request, service(request).change(question_id, "publish", actor, context(request))
    )


@router.delete("/interview-questions/{question_id}/publication")
def unpublish(request: Request, question_id: QuestionId, actor=Depends(guard("kb:edit"))):
    return respond(
        request, service(request).change(question_id, "unpublish", actor, context(request))
    )


@router.delete("/interview-questions/{question_id}")
def remove(request: Request, question_id: QuestionId, actor=Depends(guard("kb:delete"))):
    service(request).change(question_id, "delete", actor, context(request))
    return respond(request)


@router.post("/interview-import-previews")
async def preview(request: Request, subject_id: SubjectId, actor=Depends(guard("kb:upload"))):
    name = unquote(request.headers.get("x-file-name", "")).strip()
    if (
        not 4 < len(name) <= 255
        or not name.lower().endswith(".pdf")
        or any(c in "/\\" or not c.isprintable() for c in name)
    ):
        raise AppError(400, "INVALID_PDF", "请选择有效的 .pdf 文件")
    content = bytearray()
    async for chunk in request.stream():
        if len(content) + len(chunk) > importer.MAX_BYTES:
            raise AppError(400, "INVALID_PDF", "PDF 不能超过 20 MB")
        content.extend(chunk)
    data = await run_in_threadpool(
        importer.preview,
        service(request).engine,
        actor["admin_user_id"],
        subject_id,
        name,
        bytes(content),
    )
    return respond(request, data)


@router.post("/interview-imports")
def confirm(request: Request, body: Confirm, actor=Depends(guard("kb:upload"))):
    return respond(
        request, importer.confirm(service(request).engine, actor, context(request), body)
    )
