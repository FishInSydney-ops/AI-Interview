"""Add contact fields and account state without changing historical student activity."""

from alembic import op

revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""ALTER TABLE student
        ADD COLUMN phone VARCHAR(32) NULL,
        ADD COLUMN email VARCHAR(254) NULL,
        ADD COLUMN enabled INTEGER NOT NULL DEFAULT 1,
        ADD CONSTRAINT ck_student_enabled CHECK (enabled IN (0,1)),
        ADD INDEX ix_student_listing (deleted_at, enabled, id)""")


def downgrade():
    raise RuntimeError("请先备份并制定保留学员联系方式和禁用状态的回退方案。")
