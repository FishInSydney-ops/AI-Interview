"""Public homepage. Only return aggregate counts and visible stage metadata."""

from fastapi import APIRouter, Request
from pydantic import BaseModel
from sqlalchemy import and_, func, select

from app.common.responses import respond
from app.common.schemas import ApiResponse
from app.infrastructure.models import interview_question, question, stage, subject

router = APIRouter(prefix="/api/v1/portal", tags=["学员首页"])
STAGE_LIMIT = 8


class StageSummary(BaseModel):
    id: int
    name: str
    subject_id: int
    subject_name: str
    question_count: int


class HomeData(BaseModel):
    subject_count: int
    stage_count: int
    question_count: int
    interview_question_count: int
    stages: list[StageSummary]


def home_data(db):
    s, t, q, iq = subject.c, stage.c, question.c, interview_question.c
    active_stage = and_(t.deleted_at.is_(None), t.is_enabled == 1, s.deleted_at.is_(None))
    published = and_(
        q.status == "published", q.deleted_at.is_(None), q.question_type != "short_answer"
    )
    question_counts = (
        select(q.stage_id, func.count().label("n")).where(published).group_by(q.stage_id).subquery()
    )
    catalog = subject.join(stage, s.id == t.subject_id).outerjoin(
        question_counts, t.id == question_counts.c.stage_id
    )
    subjects = select(func.count()).select_from(subject).where(s.deleted_at.is_(None))
    interviews = (
        select(func.count())
        .select_from(interview_question.join(subject, iq.subject_id == s.id))
        .where(s.deleted_at.is_(None), iq.deleted_at.is_(None), iq.status == "published")
    )
    totals = (
        db.execute(
            select(
                subjects.scalar_subquery().label("subject_count"),
                func.count().label("stage_count"),
                func.coalesce(func.sum(question_counts.c.n), 0).label("question_count"),
                interviews.scalar_subquery().label("interview_question_count"),
            )
            .select_from(catalog)
            .where(active_stage)
        )
        .mappings()
        .one()
    )

    cards = (
        select(
            t.id,
            t.name,
            t.subject_id,
            s.name.label("subject_name"),
            func.coalesce(question_counts.c.n, 0).label("question_count"),
        )
        .select_from(catalog)
        .where(active_stage)
    )
    if totals["question_count"]:
        cards = cards.where(question_counts.c.n > 0).order_by(question_counts.c.n.desc())
    else:
        # With no published questions, show one stage per subject before showing second stages.
        cards = cards.order_by(
            func.row_number().over(partition_by=s.id, order_by=(t.sort_order, t.id))
        )
    cards = cards.order_by(s.sort_order, s.id, t.sort_order, t.id).limit(STAGE_LIMIT)
    return HomeData(**totals, stages=[StageSummary(**row) for row in db.execute(cards).mappings()])


@router.get("/home", response_model=ApiResponse[HomeData])
def home(request: Request):
    with request.app.state.connections.engine.connect() as db:
        return respond(request, home_data(db))
