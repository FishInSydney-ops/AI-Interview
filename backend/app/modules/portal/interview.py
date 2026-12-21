"""Student AI mock interview HTTP routes."""

from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Path, Query, Request, Response
from pydantic import BaseModel, ConfigDict, Field

from app.common.responses import respond
from app.modules.portal.auth import check_origin, cookie
from app.modules.portal.auth_service import lookup
from app.modules.portal.interview_service import InterviewService
from app.modules.portal.learning import student_for_preview

router = APIRouter(
    prefix="/api/v1/portal", tags=["学员 AI 面试"], dependencies=[Depends(check_origin)]
)

Identifier = Annotated[int, Path(gt=0, le=2**63 - 1)]
Page = Annotated[int, Query(ge=1, le=2**31 - 1)]
PageSize = Annotated[int, Query(ge=1, le=50)]
Difficulty = Literal["easy", "medium", "hard"]
SessionStatus = Literal["in_progress", "completed", "abandoned"]


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid")


class CreateInterviewBody(Input):
    subject_id: int = Field(gt=0, le=2**63 - 1)
    difficulty: Difficulty = "medium"
    question_count: Literal[3, 5, 8, 10, 15] = 10


class SubmitMessageBody(Input):
    content: str = Field(min_length=1, max_length=4000)
    elapsed_seconds: int | None = Field(None, ge=0, le=86400)


class FinishInterviewBody(Input):
    elapsed_seconds: int | None = Field(None, ge=0, le=86400)


class ProgressBody(Input):
    elapsed_seconds: int = Field(ge=0, le=86400)


def service(request: Request) -> InterviewService:
    return InterviewService(request.app.state.connections.engine)


def require_student(request: Request) -> int:
    with request.app.state.connections.engine.connect() as db:
        account, _ = lookup(db, cookie(request))
        return account["id"]


@router.get("/interviews/config")
def get_config(request: Request):
    with request.app.state.connections.engine.connect() as db:
        student_id = student_for_preview(db, request)
    settings = request.app.state.settings
    agent = request.app.state.interview_agent
    return respond(
        request,
        service(request).get_config(
            student_id,
            ai_configured=agent.is_configured,
            daily_quota=settings.interview_daily_quota,
            timeout_seconds=settings.interview_answer_timeout_seconds,
        ),
    )


@router.post("/interviews", status_code=201)
def create_interview(request: Request, body: CreateInterviewBody):
    student_id = require_student(request)
    settings = request.app.state.settings
    result = service(request).create_session(
        student_id,
        subject_id=body.subject_id,
        difficulty=body.difficulty,
        question_count=body.question_count,
        daily_quota=settings.interview_daily_quota,
        timeout_seconds=settings.interview_answer_timeout_seconds,
    )
    return respond(request, result, status=201)


@router.get("/interviews")
def list_interviews(
    request: Request,
    status: SessionStatus | None = None,
    subject_id: int | None = Query(None, gt=0, le=2**63 - 1),
    page: Page = 1,
    page_size: PageSize = 10,
):
    student_id = require_student(request)
    return respond(
        request,
        service(request).list_history(
            student_id, status=status, subject_id=subject_id, page=page, page_size=page_size
        ),
    )


@router.get("/interviews/{session_id}")
def get_interview(request: Request, session_id: Identifier):
    student_id = require_student(request)
    return respond(request, service(request).get_session_detail(student_id, session_id))


@router.post("/interviews/{session_id}/messages")
def submit_message(request: Request, session_id: Identifier, body: SubmitMessageBody):
    student_id = require_student(request)
    agent = request.app.state.interview_agent
    return respond(
        request,
        service(request).submit_message(
            student_id,
            session_id,
            content=body.content,
            elapsed_seconds=body.elapsed_seconds,
            agent=agent,
        ),
    )


@router.post("/interviews/{session_id}/finish")
def finish_interview(request: Request, session_id: Identifier, body: FinishInterviewBody):
    student_id = require_student(request)
    agent = request.app.state.interview_agent
    return respond(
        request,
        service(request).finish_session(
            student_id,
            session_id,
            elapsed_seconds=body.elapsed_seconds,
            agent=agent,
        ),
    )


@router.post("/interviews/{session_id}/abandon")
def abandon_interview(request: Request, session_id: Identifier, _body: Input):
    student_id = require_student(request)
    return respond(request, service(request).abandon_session(student_id, session_id))


@router.patch("/interviews/{session_id}/progress")
def sync_progress(request: Request, session_id: Identifier, body: ProgressBody):
    student_id = require_student(request)
    return respond(
        request, service(request).sync_progress(student_id, session_id, body.elapsed_seconds)
    )


@router.get("/interviews/{session_id}/report")
def get_report(request: Request, session_id: Identifier):
    student_id = require_student(request)
    return respond(request, service(request).get_report(student_id, session_id))


@router.get("/interviews/{session_id}/report.pdf")
def download_report_pdf(request: Request, session_id: Identifier):
    student_id = require_student(request)
    pdf_bytes, filename = service(request).export_report_pdf(student_id, session_id)
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
            "X-Content-Type-Options": "nosniff",
        },
    )
