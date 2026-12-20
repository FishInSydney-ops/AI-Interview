"""Validated, idempotent batch publisher for draft questions."""
# ruff: noqa: E402

import argparse
import json
import os
import subprocess
import sys
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from sqlalchemy import and_, select, update

from app.entry.config import Settings
from app.infrastructure import models as m
from app.infrastructure.connections import Connections
from app.modules.questions.service import answer_body, digest, validate
from app.modules.system.service import audit

RESULT_FILE = ROOT / "docs/imports/questions-publish-result.json"


def plan(engine) -> dict:
    with engine.connect() as db:
        rows = [
            dict(row)
            for row in db.execute(
                select(m.question)
                .join(m.stage, m.stage.c.id == m.question.c.stage_id)
                .join(m.subject, m.subject.c.id == m.stage.c.subject_id)
                .where(
                    and_(
                        m.question.c.deleted_at.is_(None),
                        m.question.c.status == "draft",
                        m.stage.c.deleted_at.is_(None),
                        m.stage.c.is_enabled == 1,
                        m.subject.c.deleted_at.is_(None),
                    )
                )
                .order_by(m.question.c.id)
            ).mappings()
        ]
        interview_ids = list(
            db.execute(
                select(m.interview_question.c.id)
                .join(m.subject, m.subject.c.id == m.interview_question.c.subject_id)
                .where(
                    and_(
                        m.interview_question.c.deleted_at.is_(None),
                        m.interview_question.c.status == "draft",
                        m.subject.c.deleted_at.is_(None),
                    )
                )
                .order_by(m.interview_question.c.id)
            ).scalars()
        )
        options_by_qid: dict[int, list[dict]] = {}
        if rows:
            ids = [row["id"] for row in rows]
            for opt in db.execute(
                select(
                    m.question_option.c.question_id,
                    m.question_option.c.option_order,
                    m.question_option.c.content,
                    m.question_option.c.is_correct,
                )
                .where(m.question_option.c.question_id.in_(ids))
                .order_by(m.question_option.c.option_order)
            ).mappings():
                options_by_qid.setdefault(opt["question_id"], []).append(
                    {
                        "option_order": opt["option_order"],
                        "content": opt["content"],
                        "is_correct": bool(opt["is_correct"]),
                    }
                )

    ready = []
    invalid = []
    for row in rows:
        choices = options_by_qid.get(row["id"], [])
        try:
            validate(row, choices)
        except Exception as exc:
            invalid.append({"id": row["id"], "type": row["question_type"], "reason": str(exc)})
            continue
        fingerprint = digest(
            answer_body(
                row["prompt"],
                choices,
                question_type=row["question_type"],
                reference_answer=row["reference_answer"],
            )
        )
        ready.append(
            {
                "id": row["id"],
                "question_type": row["question_type"],
                "fingerprint": fingerprint,
            }
        )
    return {"ready": ready, "invalid": invalid, "interview_ready": interview_ids}


def summarize(data: dict) -> dict:
    counts = Counter(item["question_type"] for item in data["ready"])
    return {
        "ready_count": len(data["ready"]),
        "invalid_count": len(data["invalid"]),
        "by_type": dict(counts),
        "interview_ready_count": len(data["interview_ready"]),
    }


def backup(settings: Settings) -> str:
    from dotenv import dotenv_values

    values = dotenv_values(ROOT / "docker/local/.env")
    if (values.get("MYSQL_DATABASE") or "yunshu") != settings.mysql_database:
        raise RuntimeError("备份数据库配置与目标不一致")
    directory = ROOT / "backend/.backups"
    directory.mkdir(exist_ok=True, mode=0o700)
    path = directory / (
        "before-questions-publish-" + datetime.now().strftime("%Y%m%d-%H%M%S") + ".sql"
    )
    command = [
        "docker",
        "compose",
        "-f",
        str(ROOT / "docker/local/compose.yaml"),
        "--env-file",
        str(ROOT / "docker/local/.env"),
        "exec",
        "-T",
        "mysql",
        "sh",
        "-c",
        'MYSQL_PWD="$MYSQL_ROOT_PASSWORD" exec mysqldump -uroot '
        '--single-transaction --no-tablespaces "$MYSQL_DATABASE"',
    ]
    with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as stream:
        subprocess.run(command, stdout=stream, check=True)
    return str(path.relative_to(ROOT))


def apply(engine, expected: dict) -> dict:
    now = datetime.now(UTC).replace(tzinfo=None)
    with engine.begin() as db:
        admin = (
            db.execute(
                select(m.admin_user)
                .where(
                    m.admin_user.c.is_super == 1,
                    m.admin_user.c.deleted_at.is_(None),
                    m.admin_user.c.enabled == 1,
                )
                .with_for_update()
            )
            .mappings()
            .one()
        )
        actual = plan(engine)
        if actual != expected:
            raise RuntimeError("目标题目已变化，请重新预检")
        published_count = 0
        for item in actual["ready"]:
            res = db.execute(
                update(m.question)
                .where(
                    m.question.c.id == item["id"],
                    m.question.c.deleted_at.is_(None),
                    m.question.c.status == "draft",
                )
                .values(
                    status="published",
                    last_published_fingerprint=item["fingerprint"],
                    updated_at=now,
                )
            )
            published_count += res.rowcount
        actor = {"admin_user_id": admin["id"], "username": admin["username"]}
        ctx = {
            "ip": "local-maintenance",
            "request_id": "publish-questions-" + datetime.now().strftime("%Y%m%d%H%M%S"),
        }
        if published_count:
            audit(db, actor, "question.publish.batch", f"批量上架题目:{published_count}道", ctx)
        interview_published_count = 0
        if actual["interview_ready"]:
            res = db.execute(
                update(m.interview_question)
                .where(
                    m.interview_question.c.id.in_(actual["interview_ready"]),
                    m.interview_question.c.deleted_at.is_(None),
                    m.interview_question.c.status == "draft",
                )
                .values(status="published", updated_at=now)
            )
            interview_published_count = res.rowcount
            audit(
                db,
                actor,
                "kb.publish.batch",
                f"批量上架面试题:{interview_published_count}道",
                ctx,
            )
    return {
        "published_count": published_count,
        "interview_published_count": interview_published_count,
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()

    settings = Settings()
    resources = Connections(settings)
    try:
        planned = plan(resources.engine)
        summary = summarize(planned)
        print("预检:", json.dumps(summary, ensure_ascii=False))
        if planned["invalid"]:
            print("无效题目:", json.dumps(planned["invalid"][:10], ensure_ascii=False))
            raise SystemExit(1)
        if args.apply:
            if not planned["ready"] and not planned["interview_ready"]:
                print("无需变更：没有可上架的草稿题目。")
                return
            saved_backup = backup(settings)
            print("已备份:", saved_backup)
            counts = apply(resources.engine, planned)
            report = {
                "published_at": datetime.now(UTC).isoformat(),
                "backup": saved_backup,
                "result": counts,
                "summary": summary,
            }
            RESULT_FILE.write_text(
                json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
            )
            print("实际执行:", json.dumps(counts, ensure_ascii=False))
    finally:
        resources.close()


if __name__ == "__main__":
    main()
