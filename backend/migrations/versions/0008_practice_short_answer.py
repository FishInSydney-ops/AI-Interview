"""Allow short-answer publication, random practice sessions, and AI grading snapshots."""

import sqlalchemy as sa
from alembic import op

revision = "0008"
down_revision = "0007"
branch_labels = None
depends_on = None


def _quote_ident(name: str) -> str:
    return f"`{name.replace('`', '``')}`"


def upgrade():
    inspector = sa.inspect(op.get_bind())

    question_checks = inspector.get_check_constraints("question")
    short_checks = [
        check["name"]
        for check in question_checks
        if check["name"] == "ck_question_short_answer_admin"
        or ("short_answer" in check["sqltext"] and "published" in check["sqltext"])
    ]
    if not short_checks:
        raise RuntimeError("未找到待替换的 question 简答题限制约束")
    drops_question = ", ".join(f"DROP CHECK {_quote_ident(name)}" for name in short_checks)
    op.execute(
        f"ALTER TABLE question {drops_question}, "
        "ADD CONSTRAINT ck_question_short_answer_ref CHECK ("
        "question_type <> 'short_answer' OR "
        "(reference_answer IS NOT NULL AND length(trim(reference_answer)) > 0))"
    )

    session_checks = inspector.get_check_constraints("practice_session")
    session_drops = [
        check["name"]
        for check in session_checks
        if "session_type" in check["sqltext"] or "stage_id" in check["sqltext"]
    ]
    if len(session_drops) < 2:
        raise RuntimeError("未找到待替换的 practice_session 类型或阶段约束")
    drops_session = ", ".join(f"DROP CHECK {_quote_ident(name)}" for name in session_drops)
    op.execute(
        f"ALTER TABLE practice_session {drops_session}, "
        "ADD CONSTRAINT ck_practice_session_type CHECK "
        "(session_type IN ('stage', 'mistake', 'random')), "
        "ADD CONSTRAINT ck_practice_session_stage CHECK ("
        "(session_type = 'stage' AND stage_id IS NOT NULL) "
        "OR (session_type IN ('mistake', 'random') AND stage_id IS NULL))"
    )

    answer_checks = inspector.get_check_constraints("practice_answer")
    answer_drops = [
        check["name"] for check in answer_checks if "question_type_snapshot" in check["sqltext"]
    ]
    if not answer_drops:
        raise RuntimeError("未找到待替换的 practice_answer 题型约束")
    drops_answer = ", ".join(f"DROP CHECK {_quote_ident(name)}" for name in answer_drops)
    op.execute(
        f"ALTER TABLE practice_answer {drops_answer}, "
        "ADD COLUMN submitted_answer TEXT NULL, "
        "ADD COLUMN reference_answer_snapshot TEXT NULL, "
        "ADD COLUMN ai_score INT NULL, "
        "ADD COLUMN ai_feedback TEXT NULL, "
        "ADD COLUMN ai_key_points JSON NULL, "
        "ADD CONSTRAINT ck_practice_answer_type CHECK "
        "(question_type_snapshot IN ('single', 'multiple', 'judgment', 'short_answer')), "
        "ADD CONSTRAINT ck_practice_answer_ai_score CHECK "
        "(ai_score IS NULL OR ai_score BETWEEN 0 AND 10)"
    )


def downgrade():
    raise RuntimeError("请先备份并制定保留简答题上架状态及 AI 批改数据的回退方案。")
