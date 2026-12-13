"""Store route audience and education requirements without changing existing descriptions."""

import sqlalchemy as sa
from alembic import op

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("learning_route", sa.Column("target_audience", sa.String(255), nullable=True))
    op.add_column(
        "learning_route", sa.Column("education_requirement", sa.String(255), nullable=True)
    )


def downgrade():
    raise RuntimeError("请先备份并制定保留路线资料的回退方案。")
