"""为学员端浏览器回归准备数据。只允许在专用空测试库执行。"""

import os

from sqlalchemy import insert, inspect

from app.entry.config import Settings
from app.infrastructure import models as m
from app.infrastructure.connections import Connections
from app.modules.admin_auth.security import utc_now


def main():
    settings = Settings()
    name = settings.mysql_database
    if (
        name != os.getenv("MYSQL_TEST_DATABASE")
        or not name.startswith("yunshu_test_")
        or not name.replace("_", "").isalnum()
        or settings.mysql_host not in {"localhost", "127.0.0.1"}
    ):
        raise RuntimeError("仅允许本机独立测试库，请同时设置 MYSQL_DATABASE 与 MYSQL_TEST_DATABASE")
    connections = Connections(settings)
    try:
        if inspect(connections.engine).get_table_names():
            raise RuntimeError("目标库非空，停止初始化")
        m.Base.metadata.create_all(connections.engine)
        with connections.engine.begin() as db:
            now = utc_now()

            def add(table, **fields):
                return db.execute(
                    insert(table).values(created_at=now, updated_at=now, **fields)
                ).inserted_primary_key[0]

            subject = add(m.subject, name="测试方向")
            add(m.subject, name="无路线方向")
            stage = add(m.stage, name="基础", subject_id=subject, is_enabled=0)
            course_ids = [
                add(
                    m.course,
                    stage_id=stage,
                    title=f"课程{n}",
                    status="published",
                    course_url=f"https://www.bilibili.com/video/test{n}",
                    total_episodes=n,
                    duration_minutes=64 if n == 2 else None,
                )
                for n in (2, 87)
            ]
            for index in range(1, 4):
                route = add(m.learning_route, name=f"学习路线{index}", subject_id=subject)
                if index < 3:
                    for order, course_id in enumerate(course_ids, 1):
                        db.execute(
                            insert(m.route_course).values(
                                route_id=route,
                                course_id=course_id,
                                sort_order=order,
                                created_at=now,
                            )
                        )
    finally:
        connections.close()


if __name__ == "__main__":
    main()
