"""Independent, subject-scoped interview question bank."""

import sqlparse
from alembic import op

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None

SCHEMA = """
CREATE TABLE interview_question (
    id BIGINT NOT NULL AUTO_INCREMENT,
    subject_id BIGINT NOT NULL,
    prompt TEXT NOT NULL,
    reference_answer TEXT,
    topic VARCHAR(128),
    difficulty VARCHAR(16) NOT NULL,
    tags JSON,
    status VARCHAR(16) NOT NULL,
    source_file VARCHAR(255),
    source_page INTEGER,
    source_seq INTEGER,
    source_hash VARCHAR(64),
    content_hash VARCHAR(64) NOT NULL,
    created_at DATETIME(6) NOT NULL,
    updated_at DATETIME(6) NOT NULL,
    deleted_at DATETIME(6),
    active_guard INTEGER GENERATED ALWAYS AS
        (CASE WHEN deleted_at IS NULL THEN 1 ELSE NULL END) STORED,
    PRIMARY KEY (id),
    CHECK (length(trim(prompt)) > 0),
    CHECK (difficulty IN ('easy', 'medium', 'hard')),
    CHECK (status IN ('draft', 'published', 'unpublished')),
    CHECK ((source_file IS NULL AND source_page IS NULL
            AND source_seq IS NULL AND source_hash IS NULL)
        OR (source_file IS NOT NULL AND source_hash IS NOT NULL
            AND source_page IS NOT NULL AND source_page > 0
            AND source_seq IS NOT NULL AND source_seq > 0))
)ENGINE=InnoDB CHARSET=utf8mb4 COLLATE utf8mb4_0900_bin;

CREATE INDEX ix_interview_filter ON interview_question
    (subject_id, deleted_at, status, topic);
CREATE UNIQUE INDEX uq_interview_content ON interview_question
    (subject_id, content_hash, active_guard);
CREATE UNIQUE INDEX uq_interview_source ON interview_question
    (subject_id, source_hash, source_seq, active_guard);
"""


def upgrade():
    for statement in sqlparse.split(SCHEMA):
        op.execute(statement)


def downgrade():
    raise RuntimeError("请先备份并制定保留面试题的回退方案。")
