from sqlalchemy import func, insert, or_, select, union, update

from app.common.errors import AppError
from app.infrastructure import models as m
from app.modules.admin_auth.security import utc_now
from app.modules.system.service import SystemService, audit

TABLES = {
    name: getattr(m, name)
    for name in [
        "subject",
        "stage",
        "course",
        "question",
        "learning_route",
        "course_subject_link",
        "route_course",
    ]
}


def get(db, table, entity_id, deleted=None):
    row = (
        db.execute(select(table).where(table.c.id == entity_id).with_for_update())
        .mappings()
        .first()
    )
    if not row or (deleted is not None and (row["deleted_at"] is not None) != deleted):
        raise AppError(404, "NOT_FOUND", "内容不存在或状态已变化，请刷新")
    return row


class SubjectService(SystemService):
    def listing(self, kind, deleted, page, page_size, subject_id=None, keyword=""):
        t = TABLES[kind]
        query = select(t).where(
            t.c.deleted_at.is_not(None) if deleted else t.c.deleted_at.is_(None)
        )
        if kind == "stage" and subject_id:
            query = query.where(t.c.subject_id == subject_id)
        if keyword:
            query = query.where(t.c.name.contains(keyword, autoescape=True))
        with self.engine.connect() as db:
            count = db.execute(select(func.count()).select_from(query.subquery())).scalar_one()
            rows = [
                dict(r)
                for r in db.execute(
                    query.order_by(t.c.sort_order, t.c.id)
                    .offset((page - 1) * page_size)
                    .limit(page_size)
                ).mappings()
            ]
            if kind == "subject":
                counts = dict(
                    db.execute(
                        select(m.stage.c.subject_id, func.count())
                        .where(m.stage.c.deleted_at.is_(None))
                        .group_by(m.stage.c.subject_id)
                    ).all()
                )
                for row in rows:
                    row["stage_count"] = counts.get(row["id"], 0)
            if rows:
                if kind == "subject":
                    direct = (
                        select(
                            m.course.c.id.label("course_id"), m.stage.c.subject_id.label("owner")
                        )
                        .join(m.stage, m.stage.c.id == m.course.c.stage_id)
                        .where(
                            m.course.c.deleted_at.is_not(None)
                            if deleted
                            else m.course.c.deleted_at.is_(None)
                        )
                    )
                    linked = (
                        select(
                            m.course.c.id.label("course_id"),
                            m.course_subject_link.c.subject_id.label("owner"),
                        )
                        .join(
                            m.course_subject_link,
                            m.course_subject_link.c.course_id == m.course.c.id,
                        )
                        .where(
                            m.course.c.deleted_at.is_not(None)
                            if deleted
                            else m.course.c.deleted_at.is_(None),
                            m.course_subject_link.c.deleted_at.is_not(None)
                            if deleted
                            else m.course_subject_link.c.deleted_at.is_(None),
                        )
                    )
                    courses = union(direct, linked).subquery()
                    course_counts = dict(
                        db.execute(
                            select(courses.c.owner, func.count()).group_by(courses.c.owner)
                        ).all()
                    )
                    question_counts = dict(
                        db.execute(
                            select(m.stage.c.subject_id, func.count())
                            .join(m.question, m.question.c.stage_id == m.stage.c.id)
                            .where(
                                m.question.c.deleted_at.is_not(None)
                                if deleted
                                else m.question.c.deleted_at.is_(None)
                            )
                            .group_by(m.stage.c.subject_id)
                        ).all()
                    )
                    route_counts = dict(
                        db.execute(
                            select(m.learning_route.c.subject_id, func.count())
                            .where(
                                m.learning_route.c.deleted_at.is_not(None)
                                if deleted
                                else m.learning_route.c.deleted_at.is_(None)
                            )
                            .group_by(m.learning_route.c.subject_id)
                        ).all()
                    )
                    for row in rows:
                        row.update(
                            course_count=course_counts.get(row["id"], 0),
                            question_count=question_counts.get(row["id"], 0),
                            route_count=route_counts.get(row["id"], 0),
                        )
                else:
                    question_counts = dict(
                        db.execute(
                            select(m.question.c.stage_id, func.count())
                            .where(
                                m.question.c.deleted_at.is_not(None)
                                if deleted
                                else m.question.c.deleted_at.is_(None)
                            )
                            .group_by(m.question.c.stage_id)
                        ).all()
                    )
                    for row in rows:
                        row["question_count"] = question_counts.get(row["id"], 0)
            if rows:
                ids = [r["id"] for r in rows]
                batches = dict(
                    db.execute(
                        select(
                            m.content_deletion_item.c.entity_id, m.content_deletion_item.c.batch_id
                        ).where(
                            m.content_deletion_item.c.entity_type == kind,
                            m.content_deletion_item.c.entity_id.in_(ids),
                            m.content_deletion_item.c.restored_at.is_(None),
                        )
                    ).all()
                )
                for row in rows:
                    row["deletion_batch_id"] = batches.get(row["id"])
        return dict(items=rows, total=count, page=page, page_size=page_size)

    def save(self, kind, actor, context, payload, entity_id=None):
        t = TABLES[kind]
        updating = entity_id is not None
        data = dict(payload)
        expected = data.pop("expected_updated_at", None)
        with self.writing(actor, "subject:edit" if entity_id else "subject:create") as db:
            if entity_id:
                old = get(db, t, entity_id, False)
                if expected is not None and old["updated_at"] != expected.replace(tzinfo=None):
                    raise AppError(409, "VERSION_CONFLICT", "内容已被修改，请刷新后重试")
                if kind == "stage":
                    get(db, m.subject, old["subject_id"], False)
            elif kind == "stage":
                get(db, m.subject, data["subject_id"], False)
            now = utc_now()
            if entity_id:
                db.execute(update(t).where(t.c.id == entity_id).values(**data, updated_at=now))
            else:
                entity_id = db.execute(
                    insert(t).values(**data, created_at=now, updated_at=now)
                ).inserted_primary_key[0]
            if kind == "stage" and data.get("is_enabled") is False:
                self.remove_pending(db, [entity_id])
            audit(
                db,
                actor,
                kind + (".update" if updating else ".create"),
                f"{kind}:{entity_id}",
                context,
            )
            return dict(get(db, t, entity_id))

    def affected(self, db, kind, entity_id):
        get(db, TABLES[kind], entity_id, False)
        stage_ids = (
            [entity_id]
            if kind == "stage"
            else list(
                db.execute(
                    select(m.stage.c.id).where(
                        m.stage.c.subject_id == entity_id, m.stage.c.deleted_at.is_(None)
                    )
                ).scalars()
            )
        )
        course_ids = list(
            db.execute(
                select(m.course.c.id).where(
                    m.course.c.stage_id.in_(stage_ids), m.course.c.deleted_at.is_(None)
                )
            ).scalars()
        )
        question_ids = list(
            db.execute(
                select(m.question.c.id).where(
                    m.question.c.stage_id.in_(stage_ids), m.question.c.deleted_at.is_(None)
                )
            ).scalars()
        )
        routes = set(
            db.execute(
                select(m.route_course.c.route_id)
                .join(m.learning_route, m.learning_route.c.id == m.route_course.c.route_id)
                .where(
                    m.route_course.c.course_id.in_(course_ids),
                    m.route_course.c.deleted_at.is_(None),
                    m.learning_route.c.deleted_at.is_(None),
                )
            ).scalars()
        )
        own_routes = (
            list(
                db.execute(
                    select(m.learning_route.c.id).where(
                        m.learning_route.c.subject_id == entity_id,
                        m.learning_route.c.deleted_at.is_(None),
                    )
                ).scalars()
            )
            if kind == "subject"
            else []
        )
        routes.update(own_routes)
        links = list(
            db.execute(
                select(m.course_subject_link.c.id).where(
                    m.course_subject_link.c.deleted_at.is_(None),
                    or_(
                        m.course_subject_link.c.course_id.in_(course_ids),
                        m.course_subject_link.c.subject_id == entity_id
                        if kind == "subject"
                        else False,
                    ),
                )
            ).scalars()
        )
        entities = {
            kind: [entity_id],
            "course": course_ids,
            "question": question_ids,
            "learning_route": own_routes,
            "course_subject_link": links,
        }
        interview_count = 0
        if kind == "subject":
            entities["stage"] = stage_ids
            interview_count = db.scalar(
                select(func.count())
                .select_from(m.interview_question)
                .where(
                    m.interview_question.c.subject_id == entity_id,
                    m.interview_question.c.deleted_at.is_(None),
                )
            )
        return entities, dict(
            interview_question_count=interview_count,
            stage_count=len(stage_ids),
            course_count=len(course_ids),
            question_count=len(question_ids),
            affected_route_count=len(routes),
        )

    def impact(self, kind, entity_id):
        with self.engine.begin() as db:
            _, counts = self.affected(db, kind, entity_id)
            return {kind + "_id": entity_id, **counts}

    def delete(self, kind, entity_id, actor, context):
        with self.writing(actor, "subject:delete") as db:
            entities, _ = self.affected(db, kind, entity_id)
            now = utc_now()
            batch = db.execute(
                insert(m.content_deletion_batch).values(
                    root_type=kind, root_id=entity_id, created_at=now
                )
            ).inserted_primary_key[0]
            for name, ids in entities.items():
                if not ids:
                    continue
                t = TABLES[name]
                db.execute(update(t).where(t.c.id.in_(ids)).values(deleted_at=now))
                db.execute(
                    insert(m.content_deletion_item),
                    [dict(batch_id=batch, entity_type=name, entity_id=i) for i in ids],
                )
            self.remove_pending(db, entities.get("stage", [entity_id] if kind == "stage" else []))
            audit(db, actor, kind + ".delete", f"{kind}:{entity_id};batch:{batch}", context)
            return dict(deletion_batch_id=batch)

    @staticmethod
    def remove_pending(db, stage_ids):
        questions = select(m.question.c.id).where(m.question.c.stage_id.in_(stage_ids))
        SubjectService.remove_pending_questions(db, questions)

    @staticmethod
    def remove_pending_questions(db, questions):
        sessions = list(
            db.execute(
                select(m.practice_session_item.c.session_id)
                .join(
                    m.practice_session,
                    m.practice_session.c.id == m.practice_session_item.c.session_id,
                )
                .where(
                    m.practice_session_item.c.question_id.in_(questions),
                    m.practice_session_item.c.item_status == "pending",
                    m.practice_session.c.status == "in_progress",
                )
            ).scalars()
        )
        if not sessions:
            return
        unique_sessions = list(dict.fromkeys(sessions))
        now = utc_now()
        db.execute(
            update(m.practice_session_item)
            .where(
                m.practice_session_item.c.session_id.in_(unique_sessions),
                m.practice_session_item.c.question_id.in_(questions),
                m.practice_session_item.c.item_status == "pending",
            )
            .values(item_status="removed", updated_at=now)
        )
        counts = db.execute(
            select(
                m.practice_session_item.c.session_id,
                m.practice_session_item.c.item_status,
                func.count(),
            )
            .where(m.practice_session_item.c.session_id.in_(unique_sessions))
            .group_by(
                m.practice_session_item.c.session_id,
                m.practice_session_item.c.item_status,
            )
        ).all()
        tally = {sid: {"pending": 0, "answered": 0} for sid in unique_sessions}
        for sid, status, total in counts:
            if status in tally[sid]:
                tally[sid][status] = int(total)
        for sid, state in tally.items():
            pending_count = state["pending"]
            answered_count = state["answered"]
            remaining = pending_count + answered_count
            if pending_count == 0 and answered_count > 0:
                values = dict(status="completed", completed_at=now, question_count=answered_count)
            elif pending_count == 0:
                values = dict(status="abandoned", completed_at=None, question_count=0)
            else:
                values = dict(question_count=remaining)
            db.execute(
                update(m.practice_session)
                .where(
                    m.practice_session.c.id == sid,
                    m.practice_session.c.status == "in_progress",
                )
                .values(**values)
            )
        # Already judged answers and historical sessions remain intact.
        for session_id in sorted(set(sessions)):
            rows = list(
                db.execute(
                    select(m.practice_session_item.c.item_status).where(
                        m.practice_session_item.c.session_id == session_id
                    )
                ).scalars()
            )
            if rows and all(s == "removed" for s in rows):
                db.execute(
                    update(m.practice_session)
                    .where(
                        m.practice_session.c.id == session_id,
                        m.practice_session.c.status == "in_progress",
                    )
                    .values(status="abandoned")
                )

    def restore_one(self, db, kind, entity_id):
        t = TABLES[kind]
        row = get(db, t, entity_id)
        if row["deleted_at"] is None:
            return False
        if kind in {"stage", "learning_route", "course_subject_link"}:
            parent = db.execute(
                select(m.subject.c.deleted_at).where(m.subject.c.id == row["subject_id"])
            ).first()
            if not parent or parent[0] is not None:
                raise AppError(409, "RESTORE_CONFLICT", "请先恢复所属学科")
        if kind in {"course", "question"}:
            parent = db.execute(
                select(m.stage.c.id)
                .join(m.subject, m.subject.c.id == m.stage.c.subject_id)
                .where(
                    m.stage.c.id == row["stage_id"],
                    m.stage.c.deleted_at.is_(None),
                    m.subject.c.deleted_at.is_(None),
                )
            ).first()
            if not parent:
                raise AppError(409, "RESTORE_CONFLICT", "请先恢复所属学科和阶段")
        values = dict(deleted_at=None)
        if kind in {"subject", "stage"}:
            name = row["name"]
            number = 0
            while db.execute(
                select(t.c.id).where(
                    t.c.name == name,
                    t.c.deleted_at.is_(None),
                    t.c.subject_id == row["subject_id"] if kind == "stage" else True,
                )
            ).first():
                number += 1
                suffix = "（已恢复）" if number == 1 else f"（已恢复{number}）"
                name = row["name"][: 128 - len(suffix)] + suffix
            values.update(name=name, updated_at=utc_now())
        if (
            kind == "course"
            and db.execute(
                select(t.c.id).where(t.c.course_url == row["course_url"], t.c.deleted_at.is_(None))
            ).first()
        ):
            raise AppError(409, "RESTORE_CONFLICT", "课程链接冲突，请先处理有效课程")
        if kind == "course_subject_link":
            parent = db.execute(
                select(m.course.c.id).where(
                    m.course.c.id == row["course_id"], m.course.c.deleted_at.is_(None)
                )
            ).first()
            if not parent:
                raise AppError(409, "RESTORE_CONFLICT", "请先恢复关联课程")
        db.execute(update(t).where(t.c.id == entity_id).values(**values))
        db.execute(
            update(m.content_deletion_item)
            .where(
                m.content_deletion_item.c.entity_type == kind,
                m.content_deletion_item.c.entity_id == entity_id,
                m.content_deletion_item.c.restored_at.is_(None),
            )
            .values(restored_at=utc_now())
        )
        return True

    def restore(self, kind, entity_id, actor, context):
        with self.writing(actor, "subject:delete") as db:
            self.restore_one(db, kind, entity_id)
            audit(db, actor, kind + ".restore", f"{kind}:{entity_id}", context)
            return dict(get(db, TABLES[kind], entity_id))

    def restore_batch(self, batch_id, actor, context):
        with self.writing(actor, "subject:delete") as db:
            if not db.execute(
                select(m.content_deletion_batch.c.id).where(
                    m.content_deletion_batch.c.id == batch_id
                )
            ).first():
                raise AppError(404, "NOT_FOUND", "删除批次不存在")
            items = (
                db.execute(
                    select(m.content_deletion_item).where(
                        m.content_deletion_item.c.batch_id == batch_id,
                        m.content_deletion_item.c.restored_at.is_(None),
                    )
                )
                .mappings()
                .all()
            )
            order = [
                "subject",
                "stage",
                "course",
                "question",
                "learning_route",
                "course_subject_link",
                "route_course",
            ]
            count = 0
            for item in sorted(items, key=lambda i: order.index(i["entity_type"])):
                count += self.restore_one(db, item["entity_type"], item["entity_id"])
            audit(db, actor, "content.restore_batch", f"批次:{batch_id}", context)
            return dict(deletion_batch_id=batch_id, restored_count=count)

    def move(self, kind, entity_id, direction, actor, context):
        table = TABLES[kind]
        with self.writing(actor, "subject:edit") as db:
            row = get(db, table, entity_id, False)
            query = select(table).where(table.c.deleted_at.is_(None))
            if kind == "stage":
                get(db, m.subject, row["subject_id"], False)
                query = query.where(table.c.subject_id == row["subject_id"])
            rows = (
                db.execute(query.order_by(table.c.sort_order, table.c.id).with_for_update())
                .mappings()
                .all()
            )
            ids = [item["id"] for item in rows]
            index = ids.index(entity_id)
            target = index + (-1 if direction == "up" else 1)
            if target < 0 or target >= len(ids):
                raise AppError(409, "ORDER_BOUNDARY", "已位于排序边界，请刷新")
            ids[index], ids[target] = ids[target], ids[index]
            now = utc_now()
            from sqlalchemy import case

            db.execute(
                update(table)
                .where(table.c.id.in_(ids))
                .values(
                    sort_order=case({i: rank + 1 for rank, i in enumerate(ids)}, value=table.c.id),
                    updated_at=now,
                )
            )
            audit(db, actor, kind + ".reorder", f"{kind}:{entity_id};{direction}", context)
