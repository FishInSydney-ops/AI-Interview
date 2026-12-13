from sqlalchemy import and_, case, exists, func, insert, or_, select, update

from app.common.errors import AppError
from app.infrastructure import models as m
from app.modules.admin_auth.security import utc_now
from app.modules.subjects.service import SubjectService, get
from app.modules.system.service import SystemService, audit

routes = m.learning_route
memberships = m.route_course
courses = m.course
stages = m.stage
subjects = m.subject
batches = m.content_deletion_item

course_source = courses.join(stages, courses.c.stage_id == stages.c.id).join(
    subjects, stages.c.subject_id == subjects.c.id
)
available = and_(
    courses.c.id.is_not(None),
    courses.c.deleted_at.is_(None),
    stages.c.deleted_at.is_(None),
    subjects.c.deleted_at.is_(None),
)
published = and_(available, courses.c.status == "published")
course_fields = (
    courses.c.title,
    courses.c.course_url,
    courses.c.status,
    courses.c.total_episodes,
    courses.c.duration_minutes,
    subjects.c.name.label("subject_name"),
)


def pagination(db, query, ordering, page, page_size):
    total = db.execute(select(func.count()).select_from(query.subquery())).scalar_one()
    items = db.execute(
        query.order_by(*ordering).offset((page - 1) * page_size).limit(page_size)
    ).mappings()
    return {
        "items": [dict(row) for row in items],
        "total": total,
        "page": page,
        "page_size": page_size,
    }


def require_current(route, expected):
    if expected is not None and expected != route["updated_at"]:
        raise AppError(409, "VERSION_CONFLICT", "路线已修改，请刷新后重试")


class RouteService(SystemService):
    def listing(self, subject_id, keyword, enabled, deleted, page, page_size):
        query = (
            select(
                routes,
                subjects.c.name.label("subject_name"),
                subjects.c.icon.label("subject_icon"),
                subjects.c.theme_color,
                subjects.c.deleted_at.is_not(None).label("subject_deleted"),
            )
            .join(subjects, subjects.c.id == routes.c.subject_id)
            .where(routes.c.deleted_at.is_not(None) if deleted else routes.c.deleted_at.is_(None))
        )
        if subject_id is not None:
            query = query.where(routes.c.subject_id == subject_id)
        if keyword:
            query = query.where(routes.c.name.contains(keyword, autoescape=True))
        if enabled is not None:
            query = query.where(routes.c.is_enabled == enabled)
        with self.engine.connect() as db:
            page_data = pagination(db, query, (routes.c.id.desc(),), page, page_size)
            ids = [route["id"] for route in page_data["items"]]
            if not ids:
                return page_data
            counts = {
                row.route_id: row
                for row in db.execute(
                    select(
                        memberships.c.route_id,
                        func.count().label("course_count"),
                        func.sum(case((published, 1), else_=0)).label("published_count"),
                        func.sum(case((available, courses.c.duration_minutes))).label(
                            "duration_minutes"
                        ),
                    )
                    .select_from(
                        memberships.outerjoin(
                            course_source, memberships.c.course_id == courses.c.id
                        )
                    )
                    .where(memberships.c.route_id.in_(ids), memberships.c.deleted_at.is_(None))
                    .group_by(memberships.c.route_id)
                )
            }
            batch_ids = (
                dict(
                    db.execute(
                        select(batches.c.entity_id, batches.c.batch_id).where(
                            batches.c.entity_type == "learning_route",
                            batches.c.entity_id.in_(ids),
                            batches.c.restored_at.is_(None),
                        )
                    ).all()
                )
                if deleted
                else {}
            )
            for route in page_data["items"]:
                count = counts.get(route["id"])
                route.update(
                    course_count=count.course_count if count else 0,
                    published_count=int(count.published_count) if count else 0,
                    duration_minutes=int(count.duration_minutes)
                    if count and count.duration_minutes is not None
                    else None,
                    deletion_batch_id=batch_ids.get(route["id"]),
                )
            return page_data

    def subject_options(self):
        with self.engine.connect() as db:
            return [
                dict(row)
                for row in db.execute(
                    select(subjects.c.id, subjects.c.name)
                    .where(subjects.c.deleted_at.is_(None))
                    .order_by(subjects.c.sort_order, subjects.c.id)
                ).mappings()
            ]

    def course_options(self, subject_id, scope, keyword, page, page_size):
        linked = m.course_subject_link
        same_subject = or_(
            stages.c.subject_id == subject_id,
            exists(
                select(linked.c.id).where(
                    linked.c.subject_id == subject_id,
                    linked.c.course_id == courses.c.id,
                    linked.c.deleted_at.is_(None),
                )
            ),
        )
        query = (
            select(courses.c.id.label("course_id"), *course_fields)
            .select_from(course_source)
            .where(available, same_subject if scope == "subject" else ~same_subject)
        )
        if keyword:
            query = query.where(courses.c.title.contains(keyword, autoescape=True))
        with self.engine.connect() as db:
            return pagination(db, query, (courses.c.title, courses.c.id), page, page_size)

    def create(self, values, actor, context):
        with self.writing(actor, "route:create") as db:
            get(db, subjects, values["subject_id"], False)
            now = utc_now()
            route_id = db.execute(
                insert(routes).values(**values, created_at=now, updated_at=now)
            ).inserted_primary_key[0]
            audit(db, actor, "route.create", f"路线:{route_id}", context)
            return dict(get(db, routes, route_id))

    def edit(self, route_id, values, expected, actor, context):
        with self.writing(actor, "route:edit") as db:
            route = get(db, routes, route_id, False)
            get(db, subjects, route["subject_id"], False)
            require_current(route, expected)
            self.update_route(db, route_id, **values)
            audit(db, actor, "route.update", f"路线:{route_id}", context)
            return dict(get(db, routes, route_id))

    def remove(self, route_id, actor, context):
        with self.writing(actor, "route:delete") as db:
            get(db, routes, route_id, False)
            self.update_route(db, route_id, deleted_at=utc_now())
            audit(db, actor, "route.delete", f"路线:{route_id}", context)

    def restore(self, route_id, actor, context):
        with self.writing(actor, "route:delete") as db:
            if SubjectService(self.engine).restore_one(db, "learning_route", route_id):
                self.update_route(db, route_id)
                audit(db, actor, "route.restore", f"路线:{route_id}", context)
            return dict(get(db, routes, route_id))

    @staticmethod
    def update_route(db, route_id, **values):
        db.execute(
            update(routes).where(routes.c.id == route_id).values(updated_at=utc_now(), **values)
        )

    def ordered_courses(self, route_id):
        with self.engine.connect() as db:
            route = (
                db.execute(
                    select(routes).where(routes.c.id == route_id, routes.c.deleted_at.is_(None))
                )
                .mappings()
                .first()
            )
            if not route:
                raise AppError(404, "NOT_FOUND", "路线不存在")
            return self.selection(db, route)

    @staticmethod
    def selection(db, route):
        query = (
            select(
                memberships.c.course_id,
                memberships.c.sort_order,
                *course_fields,
                available.label("available"),
            )
            .select_from(
                memberships.outerjoin(course_source, memberships.c.course_id == courses.c.id)
            )
            .where(memberships.c.route_id == route["id"], memberships.c.deleted_at.is_(None))
            .order_by(memberships.c.sort_order)
        )
        return {
            "courses": [dict(row) for row in db.execute(query).mappings()],
            "updated_at": route["updated_at"],
        }

    def replace(self, route_id, ordered, expected, actor, context):
        with self.writing(actor, "route:edit") as db:
            route = get(db, routes, route_id, False)
            get(db, subjects, route["subject_id"], False)
            require_current(route, expected)
            current = self.selection(db, route)["courses"]
            existing = {item["course_id"] for item in current}
            incoming = {item["course_id"] for item in ordered} - existing
            if incoming and incoming != set(
                db.execute(
                    select(courses.c.id)
                    .select_from(course_source)
                    .where(courses.c.id.in_(incoming), available)
                ).scalars()
            ):
                raise AppError(
                    409, "INVALID_COURSE_REFERENCE", "部分课程已删除或不可用，请刷新后重选"
                )
            if [(item["course_id"], item["sort_order"]) for item in current] == [
                (item["course_id"], item["sort_order"]) for item in ordered
            ]:
                return {"courses": current, "updated_at": route["updated_at"]}
            now = utc_now()
            db.execute(
                update(memberships)
                .where(memberships.c.route_id == route_id, memberships.c.deleted_at.is_(None))
                .values(deleted_at=now)
            )
            if ordered:
                db.execute(
                    insert(memberships),
                    [dict(route_id=route_id, created_at=now, **item) for item in ordered],
                )
            self.update_route(db, route_id)
            audit(db, actor, "route.courses.replace", f"路线:{route_id}", context)
            return self.selection(db, get(db, routes, route_id))
