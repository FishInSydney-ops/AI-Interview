import hashlib
import json

from sqlalchemy import delete, func, insert, select, update

from app.common.errors import AppError
from app.infrastructure import models as m
from app.modules.admin_auth.security import utc_now
from app.modules.subjects.service import SubjectService, get
from app.modules.system.service import SystemService, audit

questions, options, stages, subjects = m.question, m.question_option, m.stage, m.subject


def answer_body(prompt, choices, question_type=None, reference_answer=None):
    if question_type == "short_answer":
        return ["short_answer", prompt, reference_answer or ""]
    return [prompt, [[item["content"], bool(item["is_correct"])] for item in choices]]


def digest(content):
    return hashlib.sha256(json.dumps(content, ensure_ascii=False).encode()).hexdigest()


def validate(values, choices):
    kind = values["question_type"]
    if kind == "short_answer":
        if choices or not values.get("reference_answer"):
            raise AppError(400, "VALIDATION_ERROR", "简答题须填写参考答案，不可包含选项")
        return
    if values.get("reference_answer"):
        raise AppError(400, "VALIDATION_ERROR", "客观题须在选项中标记正确答案")
    correct_count = sum(item["is_correct"] for item in choices)
    if (
        len(choices) < 2
        or len({item["option_order"] for item in choices}) != len(choices)
        or (kind == "judgment" and len(choices) != 2)
        or (kind == "multiple" and correct_count < 2)
        or (kind in {"single", "judgment"} and correct_count != 1)
    ):
        raise AppError(400, "VALIDATION_ERROR", "选项数量、顺序或正确答案数量不符合题型")


def normalize(values):
    for name in ("explanation", "reference_answer", "reference_source"):
        if name in values:
            values[name] = values[name] or None
    if "tags" in values:
        values["tags"] = list(dict.fromkeys(values["tags"] or [])) or None
    if "options" in values:
        values["options"].sort(key=lambda item: item["option_order"])
    return values


def stage_options(db):
    return [
        dict(row)
        for row in db.execute(
            select(
                stages.c.id,
                stages.c.name,
                stages.c.is_enabled,
                stages.c.subject_id,
                subjects.c.name.label("subject_name"),
            )
            .join(subjects, stages.c.subject_id == subjects.c.id)
            .where(stages.c.deleted_at.is_(None), subjects.c.deleted_at.is_(None))
            .order_by(subjects.c.sort_order, subjects.c.id, stages.c.sort_order, stages.c.id)
        ).mappings()
    ]


class QuestionService(SystemService):
    def listing(self, filters, deleted, page, page_size):
        query = (
            select(
                questions.c.id,
                questions.c.stage_id,
                questions.c.question_type,
                questions.c.difficulty,
                questions.c.prompt,
                questions.c.status,
                questions.c.tags,
                questions.c.updated_at,
                questions.c.deleted_at,
                stages.c.name.label("stage_name"),
                subjects.c.name.label("subject_name"),
            )
            .join(stages, questions.c.stage_id == stages.c.id)
            .join(subjects, stages.c.subject_id == subjects.c.id)
            .where(
                questions.c.deleted_at.is_not(None) if deleted else questions.c.deleted_at.is_(None)
            )
        )
        for field, value in filters.items():
            if value is None or value == "":
                continue
            if field == "keyword":
                query = query.where(questions.c.prompt.contains(value, autoescape=True))
            elif field == "subject_id":
                query = query.where(stages.c.subject_id == value)
            else:
                query = query.where(questions.c[field] == value)
        with self.engine.connect() as db:
            total = db.execute(select(func.count()).select_from(query.subquery())).scalar_one()
            rows = db.execute(
                query.order_by(questions.c.id.desc())
                .offset((page - 1) * page_size)
                .limit(page_size)
            ).mappings()
            return {
                "items": [dict(row) for row in rows],
                "total": total,
                "page": page,
                "page_size": page_size,
            }

    def detail(self, question_id):
        with self.engine.connect() as db:
            row = (
                db.execute(select(questions).where(questions.c.id == question_id))
                .mappings()
                .first()
            )
            if row is None:
                raise AppError(404, "NOT_FOUND", "题目不存在")
            return self.with_options(db, row)

    @staticmethod
    def with_options(db, row):
        detail = dict(row)
        detail.pop("last_published_fingerprint")
        detail["options"] = [
            dict(choice, is_correct=bool(choice["is_correct"]))
            for choice in db.execute(
                select(options.c.option_order, options.c.content, options.c.is_correct)
                .where(options.c.question_id == row["id"])
                .order_by(options.c.option_order)
            ).mappings()
        ]
        return detail

    @staticmethod
    def parent(db, stage_id):
        stage = get(db, stages, stage_id, False)
        get(db, subjects, stage["subject_id"], False)
        return stage

    @staticmethod
    def insert(db, values):
        values = dict(values)
        choices = values.pop("options")
        now = utc_now()
        question_id = db.execute(
            insert(questions).values(**values, status="draft", created_at=now, updated_at=now)
        ).inserted_primary_key[0]
        if choices:
            db.execute(insert(options), [dict(question_id=question_id, **item) for item in choices])
        return question_id

    def create(self, values, actor, context):
        normalize(values)
        validate(values, values["options"])
        with self.writing(actor, "question:create") as db:
            self.parent(db, values["stage_id"])
            question_id = self.insert(db, values)
            audit(db, actor, "question.create", f"题目:{question_id}", context)
            return self.with_options(db, get(db, questions, question_id))

    def edit(self, question_id, values, expected, actor, context):
        normalize(values)
        with self.writing(actor, "question:edit") as db:
            row = get(db, questions, question_id, False)
            self.parent(db, row["stage_id"])
            if expected is not None and expected != row["updated_at"]:
                raise AppError(409, "VERSION_CONFLICT", "题目已被修改，请刷新后重试")
            previous = self.with_options(db, row)["options"]
            choices = values.pop("options", previous)
            new = {**row, **values}
            validate(new, choices)
            changed = (
                row["prompt"] != new["prompt"]
                or previous != choices
                or row["reference_answer"] != new["reference_answer"]
            )
            if changed and row["status"] == "published":
                raise AppError(409, "QUESTION_PUBLISHED", "请先下架，再修改题干、选项或答案")
            if changed:
                values["answer_revision"] = row["answer_revision"] + 1
            if previous != choices:
                db.execute(delete(options).where(options.c.question_id == question_id))
                if choices:
                    db.execute(
                        insert(options), [dict(question_id=question_id, **item) for item in choices]
                    )
            db.execute(
                update(questions)
                .where(questions.c.id == question_id)
                .values(**values, updated_at=utc_now())
            )
            audit(db, actor, "question.update", f"题目:{question_id}", context)
            return self.with_options(db, get(db, questions, question_id))

    def publication(self, question_id, publish, actor, context):
        with self.writing(actor, "question:review") as db:
            row = get(db, questions, question_id, False)
            if (row["status"] == "published") == publish:
                return self.with_options(db, row)
            values = {"status": "published" if publish else "unpublished", "updated_at": utc_now()}
            if publish:
                stage = self.parent(db, row["stage_id"])
                if not stage["is_enabled"]:
                    raise AppError(409, "STAGE_DISABLED", "请先启用所属阶段")
                choices = self.with_options(db, row)["options"]
                validate(row, choices)
                fingerprint = digest(
                    answer_body(
                        row["prompt"],
                        choices,
                        question_type=row["question_type"],
                        reference_answer=row["reference_answer"],
                    )
                )
                if row["last_published_fingerprint"] not in (None, fingerprint):
                    db.execute(
                        update(m.mistake_record)
                        .where(m.mistake_record.c.question_id == question_id)
                        .values(consecutive_correct=0)
                    )
                values["last_published_fingerprint"] = fingerprint
            else:
                SubjectService.remove_pending_questions(db, [question_id])
            db.execute(update(questions).where(questions.c.id == question_id).values(**values))
            audit(
                db,
                actor,
                "question.publish" if publish else "question.unpublish",
                f"题目:{question_id}",
                context,
            )
            return self.with_options(db, get(db, questions, question_id))

    def remove(self, question_id, actor, context):
        with self.writing(actor, "question:delete") as db:
            get(db, questions, question_id, False)
            SubjectService.remove_pending_questions(db, [question_id])
            now = utc_now()
            db.execute(
                update(questions)
                .where(questions.c.id == question_id)
                .values(deleted_at=now, updated_at=now)
            )
            audit(db, actor, "question.delete", f"题目:{question_id}", context)

    def restore(self, question_id, actor, context):
        with self.writing(actor, "question:delete") as db:
            if SubjectService(self.engine).restore_one(db, "question", question_id):
                db.execute(
                    update(questions)
                    .where(questions.c.id == question_id)
                    .values(updated_at=utc_now())
                )
                audit(db, actor, "question.restore", f"题目:{question_id}", context)
            return self.with_options(db, get(db, questions, question_id))
