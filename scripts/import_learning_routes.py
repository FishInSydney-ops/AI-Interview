"""Validated, idempotent import for learning routes and course publishing."""
# ruff: noqa: E402

import argparse
import hashlib
import json
import os
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
from inventory_sources import sheets
from sqlalchemy import and_, insert, select, update

from app.entry.config import Settings
from app.infrastructure import models as m
from app.infrastructure.connections import Connections
from app.modules.system.service import audit

ROUTES_FILE = ROOT / "docs/imports/learning-routes.json"
COURSES_XLSX = ROOT / "文档数据/B站-课程数据文件.xlsx"
RESULT_FILE = ROOT / "docs/imports/learning-routes-result.json"


def load_xlsx_courses(path: Path) -> dict[int, dict[str, str]]:
    records: dict[int, dict[str, str]] = {}
    sheet_items = list(sheets(path))
    if not sheet_items:
        raise ValueError(f"Excel 文件不包含任何工作表: {path}")
    _sheet_name, rows = sheet_items[0]
    if not rows:
        raise ValueError(f"Excel 文件缺少表头: {path}")
    headers = {value: key for key, value in rows[0].items()}
    for required in ("课程名称", "播放链接"):
        if required not in headers:
            raise ValueError(f"Excel 缺少必需列: {required}")
    for number, row in enumerate(rows[1:], 1):
        records[number] = {
            "title": row.get(headers["课程名称"], "").strip(),
            "url": row.get(headers["播放链接"], "").strip(),
        }
    return records


def validate_text(
    field: str, value: object, max_length: int, *, required: bool = False
) -> str | None:
    if value is None:
        if required:
            raise ValueError(f"字段 {field} 不能为空")
        return None
    if not isinstance(value, str):
        raise ValueError(f"字段 {field} 必须是字符串")
    stripped = value.strip()
    if required and not stripped:
        raise ValueError(f"字段 {field} 不能为空")
    if len(stripped) > max_length:
        raise ValueError(f"字段 {field} 超出长度限制 ({max_length}): {stripped[:32]}...")
    return stripped or None


def plan(engine) -> dict:
    raw_routes = json.loads(ROUTES_FILE.read_text(encoding="utf-8"))
    if not isinstance(raw_routes, dict):
        raise ValueError("learning-routes.json 顶层必须为对象")
    xlsx_records = load_xlsx_courses(COURSES_XLSX)

    with engine.connect() as db:
        subjects = {
            row["name"]: row["id"]
            for row in db.execute(
                select(m.subject.c.id, m.subject.c.name).where(m.subject.c.deleted_at.is_(None))
            ).mappings()
        }
        active_courses = list(
            db.execute(
                select(
                    m.course.c.id,
                    m.course.c.title,
                    m.course.c.course_url,
                    m.course.c.total_episodes,
                    m.course.c.status,
                )
                .select_from(
                    m.course.join(m.stage, m.course.c.stage_id == m.stage.c.id).join(
                        m.subject, m.stage.c.subject_id == m.subject.c.id
                    )
                )
                .where(
                    and_(
                        m.course.c.deleted_at.is_(None),
                        m.stage.c.deleted_at.is_(None),
                        m.subject.c.deleted_at.is_(None),
                    )
                )
                .order_by(m.course.c.id)
            ).mappings()
        )
        existing_routes = {
            (row["subject_id"], row["name"])
            for row in db.execute(
                select(m.learning_route.c.subject_id, m.learning_route.c.name).where(
                    m.learning_route.c.deleted_at.is_(None)
                )
            ).mappings()
        }

    courses_by_url = {row["course_url"]: row for row in active_courses}
    courses_to_publish = [
        row["id"]
        for row in active_courses
        if row["status"] == "unpublished" and row["total_episodes"] >= 1
    ]

    routes_to_create = []
    skipped_routes = []
    planned_keys = set()

    for subject_name, route_list in raw_routes.items():
        if subject_name not in subjects:
            raise ValueError(f"数据库中不存在有效学科: {subject_name}")
        if not isinstance(route_list, list):
            raise ValueError(f"学科 {subject_name} 下的路线必须为数组")
        subject_id = subjects[subject_name]
        for entry in route_list:
            name = validate_text("name", entry.get("name"), 128, required=True)
            target_audience = validate_text("target_audience", entry.get("target_audience"), 255)
            education_requirement = validate_text(
                "education_requirement", entry.get("education_requirement"), 255
            )
            description = validate_text("description", entry.get("description"), 1000)
            records = entry.get("records")
            if not isinstance(records, list) or not records:
                raise ValueError(f"路线 {name} 的 records 必须为非空数组")

            course_ids = []
            seen_course_ids = set()
            for record_no in records:
                if not isinstance(record_no, int) or isinstance(record_no, bool):
                    raise ValueError(f"路线 {name} 含非法 record 编号: {record_no!r}")
                excel_row = xlsx_records.get(record_no)
                if not excel_row or not excel_row["url"]:
                    raise ValueError(
                        f"路线 {name} 引用的 Excel 记录不存在或缺少播放链接: {record_no}"
                    )
                course = courses_by_url.get(excel_row["url"])
                if not course:
                    raise ValueError(
                        f"路线 {name} 引用的课程在数据库中不存在或不可用: "
                        f"record={record_no}, title={excel_row['title']}"
                    )
                if course["total_episodes"] < 1:
                    raise ValueError(
                        f"路线 {name} 引用的课程集数无效: "
                        f"id={course['id']}, title={course['title']}"
                    )
                if course["id"] in seen_course_ids:
                    raise ValueError(f"路线 {name} 包含重复课程: id={course['id']}")
                seen_course_ids.add(course["id"])
                course_ids.append(course["id"])

            key = (subject_id, name)
            if key in planned_keys:
                raise ValueError(f"源数据中存在重复路线: subject={subject_name}, name={name}")
            planned_keys.add(key)

            if key in existing_routes:
                skipped_routes.append(
                    {"subject_id": subject_id, "subject_name": subject_name, "name": name}
                )
                continue

            routes_to_create.append(
                {
                    "subject_id": subject_id,
                    "subject_name": subject_name,
                    "name": name,
                    "target_audience": target_audience,
                    "education_requirement": education_requirement,
                    "description": description,
                    "is_enabled": 1,
                    "course_ids": course_ids,
                }
            )

    return {
        "routes_to_create": routes_to_create,
        "skipped_routes": skipped_routes,
        "courses_to_publish": courses_to_publish,
    }


def summarize(data: dict) -> dict:
    return {
        "routes_to_create": len(data["routes_to_create"]),
        "route_courses_to_create": sum(len(r["course_ids"]) for r in data["routes_to_create"]),
        "routes_skipped": len(data["skipped_routes"]),
        "courses_to_publish": len(data["courses_to_publish"]),
    }


def backup(settings: Settings) -> str:
    from dotenv import dotenv_values

    values = dotenv_values(ROOT / "docker/local/.env")
    if (values.get("MYSQL_DATABASE") or "yunshu") != settings.mysql_database:
        raise RuntimeError("备份数据库配置与目标不一致")
    directory = ROOT / "backend/.backups"
    directory.mkdir(exist_ok=True, mode=0o700)
    path = directory / (
        "before-learning-routes-import-" + datetime.now().strftime("%Y%m%d-%H%M%S") + ".sql"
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
    created_route_ids = []
    route_courses_created = 0
    courses_published = 0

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
        # Rebuild under the super-admin lock to detect concurrent changes.
        actual = plan(engine)
        if actual != expected:
            raise RuntimeError("目标数据已变化，请重新预检")

        actor = {"admin_user_id": admin["id"], "username": admin["username"]}
        ctx = {
            "ip": "local-maintenance",
            "request_id": "import-routes-" + datetime.now().strftime("%Y%m%d%H%M%S"),
        }

        course_ids = actual["courses_to_publish"]
        if course_ids:
            res = db.execute(
                update(m.course)
                .where(
                    m.course.c.id.in_(course_ids),
                    m.course.c.deleted_at.is_(None),
                    m.course.c.status == "unpublished",
                )
                .values(status="published", updated_at=now)
            )
            courses_published = res.rowcount
            audit(db, actor, "course.publish.batch", f"批量上架课程:{courses_published}门", ctx)

        for item in actual["routes_to_create"]:
            route_id = db.execute(
                insert(m.learning_route).values(
                    subject_id=item["subject_id"],
                    name=item["name"],
                    description=item["description"],
                    target_audience=item["target_audience"],
                    education_requirement=item["education_requirement"],
                    is_enabled=item["is_enabled"],
                    created_at=now,
                    updated_at=now,
                )
            ).inserted_primary_key[0]
            created_route_ids.append(route_id)
            memberships = [
                {
                    "route_id": route_id,
                    "course_id": cid,
                    "sort_order": order,
                    "created_at": now,
                }
                for order, cid in enumerate(item["course_ids"], 1)
            ]
            db.execute(insert(m.route_course), memberships)
            route_courses_created += len(memberships)
            audit(db, actor, "route.create", f"路线:{route_id}", ctx)
            audit(db, actor, "route.courses.replace", f"路线:{route_id}", ctx)

    return {
        "routes_created": len(created_route_ids),
        "route_courses_created": route_courses_created,
        "courses_published": courses_published,
        "routes_skipped": len(expected["skipped_routes"]),
        "created_route_ids": created_route_ids,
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
        if args.apply:
            if not planned["routes_to_create"] and not planned["courses_to_publish"]:
                print("无需变更：所有路线已存在且无可上架课程。")
                return
            saved_backup = backup(settings)
            print("已备份:", saved_backup)
            counts = apply(resources.engine, planned)
            report = {
                "imported_at": datetime.now(UTC).isoformat(),
                "backup": saved_backup,
                "result": counts,
                "summary": summary,
                "sources_sha256": {
                    str(ROUTES_FILE.relative_to(ROOT)): hashlib.sha256(
                        ROUTES_FILE.read_bytes()
                    ).hexdigest(),
                    str(COURSES_XLSX.relative_to(ROOT)): hashlib.sha256(
                        COURSES_XLSX.read_bytes()
                    ).hexdigest(),
                },
            }
            RESULT_FILE.write_text(
                json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
            )
            print("实际执行:", json.dumps(counts, ensure_ascii=False))
    finally:
        resources.close()


if __name__ == "__main__":
    main()
