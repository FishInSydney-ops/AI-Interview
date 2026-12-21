"""AI interview sessions, question snapshots, and conversation messages."""

import sqlparse
from alembic import op

revision = "0009"
down_revision = "0008"
branch_labels = None
depends_on = None

SCHEMA = """
CREATE TABLE interview_session (
    id BIGINT NOT NULL AUTO_INCREMENT,
    student_id BIGINT NOT NULL,
    subject_id BIGINT NOT NULL,
    subject_name_snapshot VARCHAR(128) NOT NULL,
    difficulty VARCHAR(16) NOT NULL,
    requested_count INTEGER NOT NULL,
    question_count INTEGER NOT NULL,
    answer_timeout_seconds INTEGER NOT NULL DEFAULT 300,
    has_intro INTEGER NOT NULL DEFAULT 0,
    phase VARCHAR(24) NOT NULL,
    current_order INTEGER NOT NULL DEFAULT 0,
    status VARCHAR(24) NOT NULL,
    elapsed_seconds INTEGER NOT NULL DEFAULT 0,
    total_score INTEGER,
    accuracy_rate INTEGER,
    answered_count INTEGER NOT NULL DEFAULT 0,
    report_json JSON,
    started_at DATETIME(6) NOT NULL,
    completed_at DATETIME(6),
    updated_at DATETIME(6) NOT NULL,
    in_progress_guard INTEGER GENERATED ALWAYS AS
        (CASE WHEN status = 'in_progress' THEN 1 ELSE NULL END) STORED,
    PRIMARY KEY (id),
    CHECK (difficulty IN ('easy', 'medium', 'hard')),
    CHECK (requested_count IN (3, 5, 8, 10, 15)),
    CHECK (question_count BETWEEN 1 AND 15),
    CHECK (answer_timeout_seconds > 0),
    CHECK (has_intro IN (0, 1)),
    CHECK (phase IN ('intro', 'question', 'followup', 'completed')),
    CHECK (current_order >= 0),
    CHECK (status IN ('in_progress', 'completed', 'abandoned')),
    CHECK (elapsed_seconds >= 0),
    CHECK (answered_count >= 0),
    CHECK (total_score IS NULL OR total_score BETWEEN 0 AND 100),
    CHECK (accuracy_rate IS NULL OR accuracy_rate BETWEEN 0 AND 100),
    CHECK ((status = 'completed' AND completed_at IS NOT NULL)
        OR (status <> 'completed' AND completed_at IS NULL))
)ENGINE=InnoDB CHARSET=utf8mb4 COLLATE utf8mb4_0900_bin;

CREATE UNIQUE INDEX uq_interview_session_student_in_progress ON interview_session
    (student_id, in_progress_guard);
CREATE INDEX ix_interview_session_student_started ON interview_session
    (student_id, started_at);
CREATE INDEX ix_interview_session_student_subject ON interview_session
    (student_id, subject_id, status, completed_at);

CREATE TABLE interview_session_item (
    id BIGINT NOT NULL AUTO_INCREMENT,
    session_id BIGINT NOT NULL,
    question_id BIGINT NOT NULL,
    question_order INTEGER NOT NULL,
    prompt_snapshot TEXT NOT NULL,
    reference_answer_snapshot TEXT,
    topic_snapshot VARCHAR(128),
    difficulty_snapshot VARCHAR(16) NOT NULL,
    status VARCHAR(24) NOT NULL,
    initial_answer TEXT,
    followup_question TEXT,
    followup_answer TEXT,
    ai_score INTEGER,
    ai_feedback TEXT,
    ai_key_points JSON,
    asked_at DATETIME(6),
    answered_at DATETIME(6),
    PRIMARY KEY (id),
    UNIQUE (session_id, question_order),
    UNIQUE (session_id, question_id),
    CHECK (question_order > 0),
    CHECK (difficulty_snapshot IN ('easy', 'medium', 'hard')),
    CHECK (status IN ('pending', 'asking', 'followup', 'answered', 'skipped')),
    CHECK (ai_score IS NULL OR ai_score BETWEEN 0 AND 10)
)ENGINE=InnoDB CHARSET=utf8mb4 COLLATE utf8mb4_0900_bin;

CREATE INDEX ix_interview_item_session ON interview_session_item
    (session_id, question_order);

CREATE TABLE interview_message (
    id BIGINT NOT NULL AUTO_INCREMENT,
    session_id BIGINT NOT NULL,
    item_order INTEGER,
    role VARCHAR(16) NOT NULL,
    message_type VARCHAR(32) NOT NULL,
    content TEXT NOT NULL,
    score INTEGER,
    created_at DATETIME(6) NOT NULL,
    PRIMARY KEY (id),
    CHECK (role IN ('ai', 'user')),
    CHECK (message_type IN ('intro_prompt', 'intro_answer', 'question', 'answer',
        'followup_question', 'followup_answer', 'evaluation', 'closing')),
    CHECK (score IS NULL OR score BETWEEN 0 AND 10)
)ENGINE=InnoDB CHARSET=utf8mb4 COLLATE utf8mb4_0900_bin;

CREATE INDEX ix_interview_message_session ON interview_message
    (session_id, id);
"""


def upgrade():
    for statement in sqlparse.split(SCHEMA):
        op.execute(statement)


def downgrade():
    raise RuntimeError("请先备份并制定保留 AI 面试会话与报告数据的回退方案。")
