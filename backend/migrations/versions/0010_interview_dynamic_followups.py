"""Add multi-round follow-up columns to interview_session_item."""

from alembic import op

revision = "0010"
down_revision = "0009"
branch_labels = None
depends_on = None


def upgrade():
    op.execute(
        "ALTER TABLE interview_session_item "
        "ADD COLUMN followup_count INTEGER NOT NULL DEFAULT 0 AFTER followup_answer, "
        "ADD COLUMN followups_json JSON NULL AFTER followup_count, "
        "ADD CONSTRAINT ck_interview_item_followup_count CHECK (followup_count BETWEEN 0 AND 2)"
    )


def downgrade():
    raise RuntimeError("请先备份并制定保留多轮追问记录的回退方案。")
