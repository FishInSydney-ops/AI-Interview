"""Subject colour and stage emoji, preserving existing content."""

import sqlalchemy as sa
from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column(
        "subject", sa.Column("theme_color", sa.String(7), nullable=False, server_default="#7c6fcd")
    )
    op.add_column("stage", sa.Column("icon", sa.String(255), nullable=True))


def downgrade():
    raise RuntimeError("请先备份并制定保留颜色及图标数据的回退方案。")
