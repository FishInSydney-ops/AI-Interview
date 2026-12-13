from sqlalchemy import exists, func, insert, or_, select, update

from app.common.errors import AppError
from app.infrastructure import models as m
from app.modules.admin_auth.security import utc_now
from app.modules.subjects.service import SubjectService, get
from app.modules.system.service import SystemService, audit


class CourseService(SystemService):
    def listing(self, keyword, subject_id, stage_id, status, deleted, page, page_size):
        query = (
            select(
                m.course,
                m.stage.c.name.label("stage_name"),
                m.stage.c.subject_id,
                m.subject.c.name.label("subject_name"),
                m.subject.c.deleted_at.label("subject_deleted_at"),
                m.stage.c.deleted_at.label("stage_deleted_at"),
            )
            .join(m.stage, m.stage.c.id == m.course.c.stage_id)
            .join(m.subject, m.subject.c.id == m.stage.c.subject_id)
            .where(
                m.course.c.deleted_at.is_not(None) if deleted else m.course.c.deleted_at.is_(None)
            )
        )
        if keyword:
            query = query.where(m.course.c.title.contains(keyword, autoescape=True))
        if subject_id:
            query = query.where(
                or_(
                    m.stage.c.subject_id == subject_id,
                    exists(
                        select(m.course_subject_link.c.id).where(
                            m.course_subject_link.c.course_id == m.course.c.id,
                            m.course_subject_link.c.subject_id == subject_id,
                            m.course_subject_link.c.deleted_at.is_(None),
                        )
                    ),
                )
            )
        if stage_id:
            query = query.where(m.course.c.stage_id == stage_id)
        if status:
            query = query.where(m.course.c.status == status)
        with self.engine.connect() as db:
            total = db.execute(select(func.count()).select_from(query.subquery())).scalar_one()
            rows = [
                dict(r)
                for r in db.execute(
                    query.order_by(m.course.c.id.desc())
                    .offset((page - 1) * page_size)
                    .limit(page_size)
                ).mappings()
            ]
            links = (
                db.execute(
                    select(m.course_subject_link.c.course_id, m.subject.c.id, m.subject.c.name)
                    .join(m.subject, m.subject.c.id == m.course_subject_link.c.subject_id)
                    .where(
                        m.course_subject_link.c.course_id.in_([r["id"] for r in rows]),
                        m.course_subject_link.c.deleted_at.is_(None),
                        m.subject.c.deleted_at.is_(None),
                    )
                ).all()
                if rows
                else []
            )
            for row in rows:
                row["linked_subjects"] = [
                    {"id": i, "name": n} for cid, i, n in links if cid == row["id"]
                ]
        return dict(items=rows, total=total, page=page, page_size=page_size)

    @staticmethod
    def parent(db, stage_id):
        stage = get(db, m.stage, stage_id, False)
        get(db, m.subject, stage["subject_id"], False)
        return stage

    def save(self, actor, context, payload, course_id=None):
        values = dict(payload)
        expected = values.pop("expected_updated_at", None)
        linked = values.pop("subject_ids", None)
        with self.writing(actor, "course:edit" if course_id else "course:create") as db:
            if course_id:
                row = get(db, m.course, course_id, False)
                stage = self.parent(db, row["stage_id"])
                if expected and row["updated_at"] != expected:
                    raise AppError(409, "VERSION_CONFLICT", "课程已修改，请刷新")
            else:
                stage = self.parent(db, values["stage_id"])
            if linked is not None:
                if len(linked) != len(set(linked)) or stage["subject_id"] in linked:
                    raise AppError(400, "VALIDATION_ERROR", "跨学科关联重复或包含归属学科")
                for subject_id in linked:
                    get(db, m.subject, subject_id, False)
            now = utc_now()
            if course_id:
                db.execute(
                    update(m.course)
                    .where(m.course.c.id == course_id)
                    .values(**values, updated_at=now)
                )
            else:
                course_id = db.execute(
                    insert(m.course).values(**values, created_at=now, updated_at=now)
                ).inserted_primary_key[0]
            if linked is not None:
                active = list(
                    db.execute(
                        select(m.course_subject_link.c.subject_id).where(
                            m.course_subject_link.c.course_id == course_id,
                            m.course_subject_link.c.deleted_at.is_(None),
                        )
                    ).scalars()
                )
                db.execute(
                    update(m.course_subject_link)
                    .where(
                        m.course_subject_link.c.course_id == course_id,
                        m.course_subject_link.c.subject_id.not_in(linked),
                        m.course_subject_link.c.deleted_at.is_(None),
                    )
                    .values(deleted_at=now)
                )
                for sid in set(linked) - set(active):
                    db.execute(
                        insert(m.course_subject_link).values(
                            course_id=course_id, subject_id=sid, created_at=now
                        )
                    )
            audit(db, actor, "course.save", f"课程:{course_id}", context)
            return dict(get(db, m.course, course_id))

    def remove(self, actor, context, course_id):
        with self.writing(actor, "course:delete") as db:
            get(db, m.course, course_id, False)
            db.execute(
                update(m.course)
                .where(m.course.c.id == course_id)
                .values(deleted_at=utc_now(), updated_at=utc_now())
            )
            audit(db, actor, "course.delete", f"课程:{course_id}", context)

    def restore(self, actor, context, course_id):
        with self.writing(actor, "course:delete") as db:
            SubjectService(self.engine).restore_one(db, "course", course_id)
            audit(db, actor, "course.restore", f"课程:{course_id}", context)
            return dict(get(db, m.course, course_id))

    def impact(self, course_id):
        with self.engine.connect() as db:
            row = db.execute(
                select(m.course.c.id).where(
                    m.course.c.id == course_id, m.course.c.deleted_at.is_(None)
                )
            ).first()
            if not row:
                raise AppError(404, "NOT_FOUND", "课程不存在")
            count = db.execute(
                select(func.count())
                .select_from(m.route_course)
                .join(m.learning_route, m.learning_route.c.id == m.route_course.c.route_id)
                .where(
                    m.route_course.c.course_id == course_id,
                    m.route_course.c.deleted_at.is_(None),
                    m.learning_route.c.deleted_at.is_(None),
                )
            ).scalar_one()
            return {"course_id": course_id, "affected_route_count": count}

    def options(self):
        with self.engine.connect() as db:
            subjects = [
                dict(r)
                for r in db.execute(
                    select(m.subject.c.id, m.subject.c.name)
                    .where(m.subject.c.deleted_at.is_(None))
                    .order_by(m.subject.c.sort_order, m.subject.c.id)
                ).mappings()
            ]
            stages = [
                dict(r)
                for r in db.execute(
                    select(m.stage.c.id, m.stage.c.subject_id, m.stage.c.name)
                    .join(m.subject, m.subject.c.id == m.stage.c.subject_id)
                    .where(m.stage.c.deleted_at.is_(None), m.subject.c.deleted_at.is_(None))
                    .order_by(m.stage.c.sort_order, m.stage.c.id)
                ).mappings()
            ]
        return dict(subjects=subjects, stages=stages)
