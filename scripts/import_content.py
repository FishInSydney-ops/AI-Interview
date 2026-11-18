"""Validated, repeatable maintenance import; --apply writes after a private backup."""
# ruff: noqa: E402

import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
from inventory_sources import sheets
from sqlalchemy import insert, select

from app.entry.config import Settings
from app.infrastructure import models as m
from app.infrastructure.connections import Connections
from app.modules.system.service import audit


def fingerprint(stage_key, kind, prompt, options):
    return hashlib.sha256(
        json.dumps([stage_key, kind, prompt, options], ensure_ascii=False).encode()
    ).hexdigest()


def source_rows(filename):
    for sheet, rows in sheets(ROOT / "文档数据" / filename):
        headers = {v: k for k, v in rows[0].items()}
        for number, row in enumerate(rows[1:], 1):
            yield (
                {k: row.get(col, "").strip() for k, col in headers.items()},
                f"文档数据/{filename}#{sheet}:data-record-{number}",
            )


def plan(engine):
    metadata_path = ROOT / "docs/imports/course-metadata.json"
    metadata = json.loads(metadata_path.read_text()) if metadata_path.exists() else {}
    result = {
        "subjects": set(),
        "questions": [],
        "courses": [],
        "skipped": [],
        "deferred": [],
    }
    with engine.connect() as db:
        existing_courses = set(
            db.execute(
                select(m.course.c.course_url).where(m.course.c.deleted_at.is_(None))
            ).scalars()
        )
        options = {}
        for qid, order, content, correct in db.execute(
            select(
                m.question_option.c.question_id,
                m.question_option.c.option_order,
                m.question_option.c.content,
                m.question_option.c.is_correct,
            ).order_by(m.question_option.c.option_order)
        ):
            options.setdefault(qid, []).append([order, content, bool(correct)])
        seen = set()
        for row in db.execute(
            select(
                m.question.c.id,
                m.question.c.question_type,
                m.question.c.prompt,
                m.stage.c.name,
                m.subject.c.name.label("subject"),
            )
            .join(m.stage, m.stage.c.id == m.question.c.stage_id)
            .join(m.subject, m.subject.c.id == m.stage.c.subject_id)
        ).mappings():
            seen.add(
                fingerprint(
                    [row["subject"], row["name"]],
                    row["question_type"],
                    row["prompt"],
                    options.get(row["id"], []),
                )
            )
    for filename, kind in [
        ("题库管理-测试数据(单选).xlsx", "single"),
        ("题库管理-测试数据(多选).xlsx", "multiple"),
    ]:
        for row, source in source_rows(filename):
            labels = [letter for letter in "ABCDEF" if row.get("选项" + letter, "")]
            raw = row.get("正确答案", "").upper().replace("，", ",").replace("、", ",")
            answer = [x for x in re.split(r"[\s,;；]+", raw) if x]
            valid = bool(
                row.get("题干")
                and row.get("学科")
                and row.get("阶段")
                and len(labels) >= 2
                and set(answer) <= set(labels)
                and len(set(answer)) == len(answer)
            )
            valid = valid and (
                len(answer) == 1 if kind == "single" else len(answer) >= 2
            )
            difficulty = {"简单": "easy", "中等": "medium", "困难": "hard"}.get(
                row.get("难度")
            )
            if not valid or not difficulty:
                result["skipped"].append(
                    {"source": source, "reason": "字段、选项、答案或难度无效"}
                )
                continue
            opts = [
                [ord(letter) - 64, row["选项" + letter], letter in answer]
                for letter in labels
            ]
            key = fingerprint([row["学科"], row["阶段"]], kind, row["题干"], opts)
            if key in seen:
                result["skipped"].append(
                    {
                        "source": source,
                        "reason": "相同归属、题型、题干、选项和答案已存在",
                    }
                )
                continue
            seen.add(key)
            result["subjects"].add(row["学科"])
            result["questions"].append(
                dict(
                    subject=row["学科"],
                    stage=row["阶段"],
                    kind=kind,
                    prompt=row["题干"],
                    difficulty=difficulty,
                    explanation=row.get("解析") or None,
                    options=opts,
                    source=source,
                    tags=row.get("标签", ""),
                )
            )
    course_rows = list(source_rows("B站-课程数据文件.xlsx"))
    title_counts = Counter(
        (re.split("[,，]", row["所属学科"])[0].strip(), row["课程名称"])
        for row, _ in course_rows
    )
    for row, source in course_rows:
        subjects = list(
            dict.fromkeys(
                s.strip() for s in re.split("[,，]", row["所属学科"]) if s.strip()
            )
        )
        result["subjects"].update(subjects)
        url = row["播放链接"]
        if url in existing_courses:
            result["skipped"].append(
                {"source": source, "reason": "有效完整课程链接已存在"}
            )
            continue
        match = re.search(r"BV[0-9A-Za-z]+", url)
        info = metadata.get(match.group(), {}) if match else {}
        try:
            duration = int(row["时长（分钟）"]) if row.get("时长（分钟）") else None
        except ValueError:
            duration = None
        if (
            not subjects
            or not row["课程名称"]
            or len(row["课程名称"]) > 255
            or not isinstance(info.get("total_episodes"), int)
            or info["total_episodes"] < 1
        ):
            result["deferred"].append(
                {
                    "source": source,
                    "title": row["课程名称"],
                    "url": url,
                    "reason": info.get("error", "缺少可核验分集数据或必填字段"),
                }
            )
            continue
        title = row["课程名称"]
        stage = (
            title
            if len(title) <= 128
            else title[:117] + "-" + hashlib.sha256(url.encode()).hexdigest()[:10]
        )
        if title_counts[(subjects[0], title)] > 1:
            stage = title[:117] + "-" + hashlib.sha256(url.encode()).hexdigest()[:10]
        result["courses"].append(
            dict(
                subjects=subjects,
                title=title,
                stage=stage,
                url=url,
                episodes=info["total_episodes"],
                cover=row.get("封面") or None,
                duration=duration,
                source=source,
                verified_at=info["checked_at"],
                verification_url=info["source_url"],
            )
        )
        existing_courses.add(url)
    result["subjects"] = sorted(result["subjects"])
    for filename in ["题库管理-测试数据(简答).xlsx", "AI应用与智能体开发-面试题.xlsx"]:
        result["deferred"].append(
            {"source": "文档数据/" + filename, "reason": "主观内容，按确认本轮不导入"}
        )
    result["deferred"] += [
        {"source": str(p.relative_to(ROOT)), "reason": "PDF，按确认本轮不导入"}
        for p in sorted((ROOT / "文档数据/面试题文件").glob("*.pdf"))
    ]
    return result


def backup(settings):
    from dotenv import dotenv_values

    values = dotenv_values(ROOT / "docker/local/.env")
    if (values.get("MYSQL_DATABASE") or "yunshu") != settings.mysql_database:
        raise RuntimeError("备份数据库配置与目标不一致")
    directory = ROOT / "backend/.backups"
    directory.mkdir(exist_ok=True, mode=0o700)
    path = directory / (
        "before-content-import-" + datetime.now().strftime("%Y%m%d-%H%M%S") + ".sql"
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
    with os.fdopen(
        os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb"
    ) as stream:
        subprocess.run(command, stdout=stream, check=True)
    return str(path.relative_to(ROOT))


def apply(engine, expected):
    now = datetime.now(UTC).replace(tzinfo=None)
    counts = Counter()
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
        # Rebuild under the administration lock; detect a changed target rather than overwrite it.
        actual = plan(engine)
        if actual != expected:
            raise RuntimeError("目标数据已变化，请重新预览")
        subjects = {
            r["name"]: r["id"]
            for r in db.execute(
                select(m.subject).where(m.subject.c.deleted_at.is_(None))
            ).mappings()
        }
        stages = {
            (r["subject_id"], r["name"]): r["id"]
            for r in db.execute(
                select(m.stage).where(m.stage.c.deleted_at.is_(None))
            ).mappings()
        }
        actor = {"admin_user_id": admin["id"], "username": admin["username"]}
        ctx = {
            "ip": "local-maintenance",
            "request_id": "import-" + datetime.now().strftime("%Y%m%d%H%M%S"),
        }

        def log(action, target):
            audit(db, actor, action, target, ctx)

        for name in actual["subjects"]:
            if name not in subjects:
                subjects[name] = db.execute(
                    insert(m.subject).values(
                        name=name,
                        icon="📚",
                        description=None,
                        sort_order=len(subjects) + 1,
                        created_at=now,
                        updated_at=now,
                    )
                ).inserted_primary_key[0]
                counts["subjects"] += 1
                log("subject.create", "导入学科:" + str(subjects[name]))

        def stage_id(subject, title):
            key = (subjects[subject], title)
            if key not in stages:
                stages[key] = db.execute(
                    insert(m.stage).values(
                        subject_id=key[0],
                        name=title,
                        icon="📖",
                        sort_order=sum(s == key[0] for s, _ in stages) + 1,
                        is_enabled=1,
                        created_at=now,
                        updated_at=now,
                    )
                ).inserted_primary_key[0]
                counts["stages"] += 1
                log("stage.create", "导入阶段:" + str(stages[key]))
            return stages[key]

        for q in actual["questions"]:
            qid = db.execute(
                insert(m.question).values(
                    stage_id=stage_id(q["subject"], q["stage"]),
                    question_type=q["kind"],
                    difficulty=q["difficulty"],
                    prompt=q["prompt"],
                    explanation=q["explanation"],
                    reference_source=q["source"],
                    status="draft",
                    created_at=now,
                    updated_at=now,
                )
            ).inserted_primary_key[0]
            db.execute(
                insert(m.question_option),
                [
                    dict(
                        question_id=qid,
                        option_order=n,
                        content=text,
                        is_correct=int(correct),
                    )
                    for n, text, correct in q["options"]
                ],
            )
            counts["questions"] += 1
            log("question.create", "导入草稿题:" + str(qid))
        for course in actual["courses"]:
            cid = db.execute(
                insert(m.course).values(
                    stage_id=stage_id(course["subjects"][0], course["stage"]),
                    title=course["title"],
                    course_url=course["url"],
                    total_episodes=course["episodes"],
                    status="unpublished",
                    cover_url=course["cover"],
                    duration_minutes=course["duration"],
                    description="导入来源："
                    + course["source"]
                    + "；分集核验："
                    + course["verified_at"],
                    created_at=now,
                    updated_at=now,
                )
            ).inserted_primary_key[0]
            for subject in course["subjects"][1:]:
                db.execute(
                    insert(m.course_subject_link).values(
                        course_id=cid, subject_id=subjects[subject], created_at=now
                    )
                )
                counts["course_subject_links"] += 1
            counts["courses"] += 1
            log("course.create", "导入未上架课程:" + str(cid))
    return dict(counts)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    settings = Settings()
    resources = Connections(settings)
    try:
        result = plan(resources.engine)
        summary = {
            "planned_subject_names": len(result["subjects"]),
            "questions": len(result["questions"]),
            "courses": len(result["courses"]),
            "skipped": len(result["skipped"]),
            "deferred": len(result["deferred"]),
        }
        result["summary"] = summary
        target = ROOT / "docs/imports/content-import-plan.json"
        target.write_text(json.dumps(result, ensure_ascii=False, indent=2))
        if args.apply:
            saved = backup(settings)
            expected = {k: v for k, v in result.items() if k != "summary"}
            counts = apply(resources.engine, expected)
            report = {
                "imported_at": datetime.now(UTC).isoformat(),
                "backup": saved,
                "created": counts,
                "summary": summary,
                "sources_sha256": {
                    str(p.relative_to(ROOT)): hashlib.sha256(p.read_bytes()).hexdigest()
                    for p in (ROOT / "文档数据").glob("*.xlsx")
                },
            }
            (ROOT / "docs/imports/content-import-result.json").write_text(
                json.dumps(report, ensure_ascii=False, indent=2)
            )
            print("实际创建:", counts)
        print("预检:", summary)
    finally:
        resources.close()


if __name__ == "__main__":
    main()
