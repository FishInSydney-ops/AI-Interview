"""Student question bank, practice session, and statistics routes."""

from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Path, Query, Request
from pydantic import BaseModel, ConfigDict, Field

from app.common.responses import respond
from app.modules.portal.auth import check_origin, cookie
from app.modules.portal.auth_service import lookup
from app.modules.portal.learning import student_for_preview
from app.modules.portal.practice_service import (
    PracticeService,
    PresentationSigner,
    derive_token_secret,
)

router = APIRouter(
    prefix="/api/v1/portal", tags=["学员题库与刷题"], dependencies=[Depends(check_origin)]
)

Identifier = Annotated[int, Path(gt=0, le=2**63 - 1)]
Page = Annotated[int, Query(ge=1, le=2**31 - 1)]
PageSize = Annotated[int, Query(ge=1, le=100)]
QuestionType = Literal["single", "multiple", "judgment", "short_answer"]
Difficulty = Literal["easy", "medium", "hard"]
SessionType = Literal["stage", "random", "mistake"]
SessionStatus = Literal["in_progress", "completed", "abandoned"]
MistakeStatus = Literal["pending", "mastered"]
MistakeLevel = Literal["occasional", "repeated", "frequent"]


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid")


class CreateSessionBody(Input):
    session_type: SessionType
    stage_id: int | None = Field(None, gt=0, le=2**63 - 1)
    question_id: int | None = Field(None, gt=0, le=2**63 - 1)
    order_mode: Literal["random", "sequential"] = "random"
    question_type: QuestionType | None = None
    question_limit: int = Field(10, ge=1, le=10)


class SubmitAnswerBody(Input):
    presentation_token: str = Field(min_length=1, max_length=1024)
    selected_orders: list[int] | None = Field(None, max_length=20)
    submitted_answer: str | None = Field(None, max_length=4000)


def service(request: Request) -> PracticeService:
    secret = derive_token_secret(request.app.state.settings)
    return PracticeService(request.app.state.connections.engine, PresentationSigner(secret))


def require_student(request: Request) -> int:
    with request.app.state.connections.engine.connect() as db:
        account, _ = lookup(db, cookie(request))
        return account["id"]


@router.get("/question-bank/subjects")
def question_bank_subjects(request: Request):
    return respond(request, {"items": service(request).question_bank_subjects()})


@router.get("/subjects/{subject_id}/stages")
def subject_stages(
    request: Request,
    subject_id: Identifier,
    has_questions: bool = False,
    page: Page = 1,
    page_size: PageSize = 50,
):
    with request.app.state.connections.engine.connect() as db:
        student_id = student_for_preview(db, request)
    return respond(
        request,
        service(request).subject_stages(
            subject_id, student_id, page, page_size, has_questions=has_questions
        ),
    )


@router.get("/stages/{stage_id}/questions")
def stage_questions(
    request: Request,
    stage_id: Identifier,
    question_type: QuestionType | None = None,
    difficulty: Difficulty | None = None,
    keyword: str = Query("", max_length=128),
    page: Page = 1,
    page_size: PageSize = 20,
):
    return respond(
        request,
        service(request).stage_questions(
            stage_id, question_type, difficulty, keyword.strip(), page, page_size
        ),
    )


@router.get("/questions/{question_id}")
def question_detail(request: Request, question_id: Identifier):
    return respond(request, service(request).question_detail(question_id))


@router.get("/me/statistics")
def my_statistics(request: Request):
    student_id = require_student(request)
    return respond(request, service(request).student_statistics(student_id))


@router.post("/practice-sessions", status_code=201)
def create_session(request: Request, body: CreateSessionBody):
    student_id = require_student(request)
    result = service(request).create_session(
        student_id,
        session_type=body.session_type,
        stage_id=body.stage_id,
        question_id=body.question_id,
        order_mode=body.order_mode,
        question_type=body.question_type,
        question_limit=body.question_limit,
    )
    return respond(request, result, status=201)


@router.get("/mistakes")
def list_mistakes(
    request: Request,
    status: MistakeStatus | None = None,
    level: MistakeLevel | None = None,
    subject_id: int | None = Query(None, gt=0, le=2**63 - 1),
    question_type: QuestionType | None = None,
    keyword: str = Query("", max_length=128),
    page: Page = 1,
    page_size: PageSize = 15,
):
    student_id = require_student(request)
    return respond(
        request,
        service(request).list_mistakes(
            student_id,
            status=status,
            level=level,
            subject_id=subject_id,
            question_type=question_type,
            keyword=keyword.strip(),
            page=page,
            page_size=page_size,
        ),
    )


@router.delete("/mistakes/{question_id}")
def delete_mistake(request: Request, question_id: Identifier):
    student_id = require_student(request)
    service(request).remove_mistake(student_id, question_id)
    return respond(request)


@router.get("/practice-sessions")
def list_sessions(
    request: Request,
    status: SessionStatus | None = None,
    session_type: SessionType | None = None,
    page: Page = 1,
    page_size: PageSize = 20,
):
    student_id = require_student(request)
    return respond(
        request, service(request).list_sessions(student_id, status, session_type, page, page_size)
    )


@router.get("/practice-sessions/{session_id}")
def get_session(request: Request, session_id: Identifier):
    student_id = require_student(request)
    return respond(request, service(request).get_session_detail(student_id, session_id))


@router.post("/practice-sessions/{session_id}/abandonment")
def abandon_session(request: Request, session_id: Identifier, _body: Input):
    student_id = require_student(request)
    return respond(request, service(request).abandon_session(student_id, session_id))


@router.post("/practice-sessions/{session_id}/items/{question_id}/presentations")
def present_item(request: Request, session_id: Identifier, question_id: Identifier, _body: Input):
    student_id = require_student(request)
    return respond(request, service(request).present_question(student_id, session_id, question_id))


@router.post("/practice-sessions/{session_id}/items/{question_id}/answers")
def answer_item(
    request: Request,
    session_id: Identifier,
    question_id: Identifier,
    body: SubmitAnswerBody,
):
    student_id = require_student(request)
    grader = request.app.state.short_answer_grader
    return respond(
        request,
        service(request).submit_answer(
            student_id,
            session_id,
            question_id,
            presentation_token=body.presentation_token,
            selected_orders=body.selected_orders,
            submitted_answer=body.submitted_answer,
            grader=grader,
        ),
    )
