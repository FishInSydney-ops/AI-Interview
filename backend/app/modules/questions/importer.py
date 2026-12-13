import re
import secrets
import threading
import time
from collections import Counter, defaultdict

from pydantic import ValidationError
from sqlalchemy import select

from app.common.errors import AppError
from app.common.xlsx import read_rows
from app.modules.questions.schemas import QuestionInput
from app.modules.questions.service import (
    QuestionService,
    answer_body,
    digest,
    normalize,
    options,
    questions,
    stage_options,
    validate,
)
from app.modules.system.service import audit

HEADERS = {"题干", "学科", "阶段", "题型", "难度", "正确答案"}
TYPES = {
    "单选": "single",
    "单选题": "single",
    "多选": "multiple",
    "多选题": "multiple",
    "判断": "judgment",
    "判断题": "judgment",
    "简答": "short_answer",
    "简答题": "short_answer",
}
DIFFICULTIES = {"简单": "easy", "中等": "medium", "困难": "hard"}
SEPARATOR = re.compile(r"[,，、;；\n]+")
EXPIRES_IN = 1800
cache = {}
lock = threading.Lock()


def parse_excel(content, filename):
    result = []
    for number, row in read_rows(content, HEADERS):
        record = {
            "row": number,
            "prompt": row["题干"][:180],
            "subject": row["学科"][:128],
            "stage": row["阶段"][:128],
            "question_type": TYPES.get(row["题型"]),
            "values": None,
        }
        try:
            kind = record["question_type"]
            difficulty = DIFFICULTIES.get(row["难度"])
            if not kind or not difficulty:
                raise ValueError("无法识别题型或难度")
            if not all(0 < len(row[field]) <= 128 for field in ("学科", "阶段")):
                raise ValueError("学科和阶段不能为空或超过128字")
            choices = {label: row["选项" + label] for label in "ABCDEF" if row.get("选项" + label)}
            answer = row["正确答案"]
            letters = []
            if kind != "short_answer":
                letters = re.findall(r"[A-F]", answer.upper())
                if (
                    re.search(r"[^A-F\s,，、;；]", answer.upper())
                    or len(set(letters)) != len(letters)
                    or not set(letters) <= choices.keys()
                ):
                    raise ValueError("正确答案须引用存在且不重复的选项字母")
            values = QuestionInput(
                stage_id=1,
                question_type=kind,
                difficulty=difficulty,
                prompt=row["题干"],
                explanation=row.get("解析"),
                reference_source=f"{filename}#第{number}行",
                reference_answer=answer if kind == "short_answer" else None,
                tags=[tag.strip() for tag in SEPARATOR.split(row.get("标签", "")) if tag.strip()],
                options=[
                    dict(
                        option_order=ord(label) - ord("A") + 1,
                        content=content,
                        is_correct=label in letters,
                    )
                    for label, content in choices.items()
                ],
            ).model_dump(exclude={"stage_id"})
            normalize(values)
            validate(values, values["options"])
            record.update(values=values, message="")
        except ValidationError as error:
            field = ".".join(map(str, error.errors()[0]["loc"]))
            record.update(message=f"字段 {field} 缺失或超长")
        except AppError as error:
            record.update(message=error.message)
        except ValueError as error:
            record.update(message=str(error))
        result.append(record)
    return result


def key(row, choices):
    return digest(
        [
            row["stage_id"],
            row["question_type"],
            answer_body(row["prompt"], choices),
            row["reference_answer"],
        ]
    )


def classify(db, records):
    by_name = {(stage["subject_name"], stage["name"]): stage["id"] for stage in stage_options(db)}
    stage_ids = {
        by_name[(row["subject"], row["stage"])]
        for row in records
        if row["values"] and (row["subject"], row["stage"]) in by_name
    }
    existing = set()
    if stage_ids:
        choices = defaultdict(list)
        for choice in db.execute(
            select(options)
            .join(questions, options.c.question_id == questions.c.id)
            .where(questions.c.stage_id.in_(stage_ids))
            .order_by(options.c.option_order)
        ).mappings():
            choices[choice["question_id"]].append(choice)
        existing = {
            key(row, choices[row["id"]])
            for row in db.execute(
                select(
                    questions.c.id,
                    questions.c.stage_id,
                    questions.c.question_type,
                    questions.c.prompt,
                    questions.c.reference_answer,
                ).where(questions.c.stage_id.in_(stage_ids))
            ).mappings()
        }

    result = []
    for row in records:
        stage_id = by_name.get((row["subject"], row["stage"]))
        message = row["message"]
        state = "invalid"
        if row["values"]:
            if not stage_id or row.get("stage_id", stage_id) != stage_id:
                message = "找不到同名学科和阶段，或阶段归属已变化"
            else:
                values = dict(row["values"], stage_id=stage_id)
                fingerprint = key(values, values["options"])
                state = "duplicate" if fingerprint in existing else "ready"
                message = (
                    "相同题目已存在（含回收站）或本表重复，不覆盖"
                    if state == "duplicate"
                    else "可导入为草稿"
                )
                existing.add(fingerprint)
        result.append(dict(row, state=state, message=message, stage_id=stage_id))
    return result


def preview(engine, owner, content, filename):
    records = parse_excel(content, filename)
    with engine.connect() as db:
        rows = classify(db, records)
    token = secrets.token_urlsafe(32)
    with lock:
        now = time.monotonic()
        for expired in [entry for entry, item in cache.items() if item[0] <= now]:
            del cache[expired]
        counts = Counter(row["state"] for row in rows)
        if counts["ready"]:
            if len(cache) >= 12:
                raise AppError(429, "RATE_LIMITED", "待确认文件过多，请稍后重试")
            cache[token] = (now + EXPIRES_IN, owner, rows)
    return {
        "preview_token": token if counts["ready"] else None,
        "expires_in": EXPIRES_IN,
        "rows": [
            {field: value for field, value in row.items() if field != "values"} for row in rows
        ],
        **{f"{state}_count": counts[state] for state in ("ready", "duplicate", "invalid")},
    }


def apply_rows(db, rows, actor, context):
    ready = [row for row in rows if row["state"] == "ready"]
    counts = Counter(row["state"] for row in rows if row["state"] != "ready")
    for row in classify(db, ready):
        counts[row["state"]] += 1
        if row["state"] == "ready":
            QuestionService.insert(db, dict(row["values"], stage_id=row["stage_id"]))
    audit(
        db,
        actor,
        "question.import",
        f"新增{counts['ready']}；重复{counts['duplicate']}；无效{counts['invalid']}",
        context,
    )
    return {
        "created_count": counts["ready"],
        "duplicate_count": counts["duplicate"],
        "invalid_count": counts["invalid"],
    }


def confirm(engine, actor, context, token):
    with lock:
        entry = cache.get(token)
        if not entry or entry[0] <= time.monotonic() or entry[1] != actor["admin_user_id"]:
            raise AppError(409, "IMPORT_EXPIRED", "预览已过期、已确认或不属于当前账号，请重新上传")
        del cache[token]
    with QuestionService(engine).writing(actor, "question:import") as db:
        return apply_rows(db, entry[2], actor, context)
