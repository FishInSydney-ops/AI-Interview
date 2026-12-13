"""Store internal short-answer questions and Excel labels."""

import sqlalchemy as sa
from alembic import op

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None


def upgrade():
    checks = sa.inspect(op.get_bind()).get_check_constraints("question")
    previous_type_check = next(
        check["name"] for check in checks if "question_type" in check["sqltext"]
    )
    op.execute(
        f"ALTER TABLE question DROP CHECK `{previous_type_check.replace('`', '``')}`, "
        "ADD COLUMN reference_answer TEXT NULL, ADD COLUMN tags JSON NULL, "
        "ADD CONSTRAINT ck_question_type "
        "CHECK (question_type IN ('single', 'multiple', 'judgment', 'short_answer')), "
        "ADD CONSTRAINT ck_question_short_answer_admin CHECK (question_type <> 'short_answer' OR "
        "(status <> 'published' AND reference_answer IS NOT NULL "
        "AND length(trim(reference_answer)) > 0))"
    )


def downgrade():
    raise RuntimeError("请先备份并制定保留简答题及标签数据的回退方案。")
