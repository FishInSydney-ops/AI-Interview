from datetime import timezone

from sqlalchemy import func, insert, or_, select, update

from app.common.errors import AppError
from app.infrastructure.models import interview_question as bank
from app.infrastructure.models import subject
from app.modules.admin_auth.security import utc_now
from app.modules.questions.service import digest
from app.modules.subjects.service import get
from app.modules.system.service import SystemService, audit

COLUMNS = [
    bank.c.id,
    bank.c.subject_id,
    subject.c.name.label("subject_name"),
    bank.c.prompt,
    bank.c.topic,
    bank.c.difficulty,
    bank.c.tags,
    bank.c.status,
    bank.c.source_file,
    bank.c.source_page,
    bank.c.source_seq,
    bank.c.updated_at,
]


def visible(*fields):
    return (
        select(*fields)
        .select_from(bank)
        .join(subject, subject.c.id == bank.c.subject_id)
        .where(subject.c.deleted_at.is_(None), bank.c.deleted_at.is_(None))
    )


def fingerprint(row):
    return digest([row["prompt"].strip(), (row["reference_answer"] or "").strip()])


def duplicates(db, subject_id, rows, file_hash=None):
    keys = [fingerprint(row) for row in rows]
    match = bank.c.content_hash.in_(keys)
    if file_hash:
        match = or_(match, bank.c.source_hash == file_hash)
    existing = db.execute(
        select(bank.c.content_hash, bank.c.source_hash, bank.c.source_seq).where(
            bank.c.subject_id == subject_id, bank.c.deleted_at.is_(None), match
        )
    )
    seen, sources = set(), set()
    for key, source, seq in existing:
        seen.add(key)
        if file_hash and source == file_hash:
            sources.add(seq)
    for row, key in zip(rows, keys, strict=True):
        row["content_hash"] = key
        row["duplicate"] = key in seen or row.get("seq") in sources
        if not row["duplicate"]:
            seen.add(key)


def draft(row, subject_id, batch, now):
    return dict(
        subject_id=subject_id,
        status="draft",
        topic=batch.topic or None,
        difficulty=batch.difficulty,
        tags=list(dict.fromkeys(batch.tags)) or None,
        prompt=row["prompt"].strip(),
        reference_answer=row["reference_answer"] or None,
        content_hash=row["content_hash"],
        created_at=now,
        updated_at=now,
    )


def detail(db, question_id):
    row = (
        db.execute(
            visible(*COLUMNS, bank.c.reference_answer, bank.c.created_at).where(
                bank.c.id == question_id
            )
        )
        .mappings()
        .first()
    )
    if not row:
        raise AppError(404, "NOT_FOUND", "面试题或所属学科不存在")
    return dict(row)


class InterviewService(SystemService):
    def options(self, subject_id, vocabulary):
        with self.engine.connect() as db:
            subjects = db.execute(
                select(subject.c.id, subject.c.name)
                .where(subject.c.deleted_at.is_(None))
                .order_by(subject.c.sort_order, subject.c.id)
            ).mappings()
            counts = visible(bank.c.topic, func.count()).where(bank.c.topic.is_not(None))
            if subject_id:
                counts = counts.where(bank.c.subject_id == subject_id)
            topics = dict(db.execute(counts.group_by(bank.c.topic).order_by(bank.c.topic)).all())
            return dict(
                subjects=[dict(item) for item in subjects],
                topics=[
                    dict(name=name, count=topics.get(name, 0), configured=name in vocabulary)
                    for name in dict.fromkeys([*vocabulary, *topics])
                ],
            )

    def listing(self, filters, page, page_size, search=False):
        query = visible(*COLUMNS)
        if filters.get("unclassified"):
            query = query.where(bank.c.topic.is_(None))
        for key in ("topic", "subject_id", "difficulty", "status"):
            if filters.get(key):
                query = query.where(bank.c[key] == filters[key])
        keyword = filters["keyword"].strip()
        if search:
            if not keyword:
                raise AppError(400, "VALIDATION_ERROR", "请输入检索关键词")
            query = query.where(
                bank.c.status == "published",
                or_(
                    bank.c.prompt.icontains(keyword, autoescape=True),
                    bank.c.topic.icontains(keyword, autoescape=True),
                    bank.c.reference_answer.icontains(keyword, autoescape=True),
                ),
            )
        elif keyword:
            query = query.where(bank.c.prompt.icontains(keyword, autoescape=True))
        with self.engine.connect() as db:
            total = db.scalar(select(func.count()).select_from(query.subquery()))
            records = db.execute(
                query.order_by(bank.c.id.desc()).offset((page - 1) * page_size).limit(page_size)
            ).mappings()
            return dict(
                items=[dict(r) for r in records], total=total, page=page, page_size=page_size
            )

    def create(self, body, actor, context):
        with self.writing(actor, "kb:upload") as db:
            get(db, subject, body.subject_id, False)
            row = body.model_dump()
            duplicates(db, body.subject_id, [row])
            if row["duplicate"]:
                raise AppError(409, "DUPLICATE_QUESTION", "该方向已有相同题干和参考答案")
            values = draft(row, body.subject_id, body, utc_now())
            question_id = db.execute(insert(bank).values(**values)).inserted_primary_key[0]
            audit(db, actor, "kb.create", f"面试题:{question_id}", context)
            return detail(db, question_id)

    def change(self, question_id, action, actor, context, edit=None):
        with self.writing(actor, "kb:delete" if action == "delete" else "kb:edit") as db:
            row = get(db, bank, question_id, False)
            get(db, subject, row["subject_id"], False)
            now = utc_now()
            if action == "edit":
                expected = edit.expected_updated_at.astimezone(timezone.utc).replace(tzinfo=None)
                if expected != row["updated_at"]:
                    raise AppError(409, "VERSION_CONFLICT", "题目已变更，请刷新后重试")
                values = dict(topic=edit.topic or None, difficulty=edit.difficulty)
            elif action == "delete":
                values = dict(deleted_at=now)
            elif action == "publish":
                values = dict(status="published")
            else:
                if row["status"] != "published":
                    raise AppError(409, "NOT_PUBLISHED", "该题尚未上架")
                values = dict(status="unpublished")
            db.execute(
                update(bank).where(bank.c.id == question_id).values(**values, updated_at=now)
            )
            audit(db, actor, f"kb.{action}", f"面试题:{question_id}", context)
            if action != "delete":
                return detail(db, question_id)
