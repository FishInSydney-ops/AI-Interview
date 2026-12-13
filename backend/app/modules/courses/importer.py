"""Excel preview/confirm import. No database writes during parsing or network checks."""

import hashlib
import io
import json
import re
import secrets
import threading
import time
import urllib.request
import xml.etree.ElementTree as ET
from zipfile import BadZipFile, ZipFile

from sqlalchemy import func, insert, select

from app.common.errors import AppError
from app.infrastructure import models as m
from app.modules.admin_auth.security import utc_now
from app.modules.courses.service import CourseService
from app.modules.system.service import audit, require

NS = {"s": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
HEADERS = {"课程名称", "所属学科", "来源", "时长（分钟）", "BV号", "封面", "播放链接"}
CACHE = {}
LOCK = threading.Lock()


def parse(content):
    try:
        with ZipFile(io.BytesIO(content)) as archive:
            members = archive.infolist()
            if len(members) > 2000 or sum(f.file_size for f in members) > 50 * 1024 * 1024:
                raise ValueError("Excel解压体积过大")

            def xml(name):
                raw = archive.read(name)
                if b"<!DOCTYPE" in raw or b"<!ENTITY" in raw:
                    raise ValueError("不支持XML实体")
                return ET.fromstring(raw)

            shared = []
            if "xl/sharedStrings.xml" in archive.namelist():
                shared = [
                    "".join(t.text or "" for t in item.findall(".//s:t", NS))
                    for item in xml("xl/sharedStrings.xml").findall("s:si", NS)
                ]
            sheet = "xl/worksheets/sheet1.xml"
            rows = []
            for row in xml(sheet).findall("s:sheetData/s:row", NS):
                cells = {}
                for c in row.findall("s:c", NS):
                    v = c.find("s:v", NS)
                    value = (
                        v.text
                        if v is not None
                        else "".join(t.text or "" for t in c.findall(".//s:t", NS))
                    )
                    if c.get("t") == "s":
                        value = shared[int(value)]
                    if c.find("s:f", NS) is not None:
                        raise ValueError("请将公式转为值后导入")
                    cells[re.sub("[0-9]", "", c.get("r", ""))] = value or ""
                if any(cells.values()):
                    rows.append((int(row.get("r", "0")), cells))
            if not rows:
                raise ValueError("Excel为空")
            headers = {v.strip(): k for k, v in rows[0][1].items()}
            if not HEADERS <= set(headers):
                raise ValueError("缺少列：" + "、".join(sorted(HEADERS - set(headers))))
            if len(rows) > 501:
                raise ValueError("每次最多导入500行，请拆分文件")
            return [
                (n, {h: cells.get(col, "").strip() for h, col in headers.items()})
                for n, cells in rows[1:]
            ]
    except (BadZipFile, KeyError, IndexError, ValueError, ET.ParseError) as exc:
        raise AppError(
            400, "INVALID_EXCEL", str(exc) if isinstance(exc, ValueError) else "Excel文件结构无效"
        ) from None


def episode_lookup(url):
    match = re.search(r"BV[0-9A-Za-z]+", url)
    if not match:
        raise ValueError("无法识别B站视频链接，请补充分集数")
    endpoint = "https://api.bilibili.com/x/web-interface/view?bvid=" + match.group()
    with urllib.request.urlopen(
        urllib.request.Request(endpoint, headers={"User-Agent": "Mozilla/5.0"}), timeout=5
    ) as response:
        doc = json.load(response)
    data = doc.get("data") or {}
    pages = data.get("pages") or []
    if (
        doc.get("code") != 0
        or not pages
        or data.get("videos") != len(pages)
        or [p.get("page") for p in pages] != list(range(1, len(pages) + 1))
    ):
        raise ValueError("B站分集数无法核实，请补充视频总集数")
    return len(pages)


def prepare(engine, content):
    rows = parse(content)
    result = []
    seen = set()
    started = time.monotonic()
    with engine.connect() as db:
        urls = set(
            db.execute(
                select(m.course.c.course_url).where(m.course.c.deleted_at.is_(None))
            ).scalars()
        )
        names = set(
            db.execute(select(m.subject.c.name).where(m.subject.c.deleted_at.is_(None))).scalars()
        )
    for number, row in rows:
        record = {"row": number, "title": row["课程名称"], "state": "ready", "message": ""}
        try:
            url = row["播放链接"]
            if url in seen or url in urls:
                record.update(state="duplicate", message="完整播放链接已存在，不覆盖")
                result.append(record)
                continue
            seen.add(url)
            subjects = list(
                dict.fromkeys(s.strip() for s in re.split("[,，]", row["所属学科"]) if s.strip())
            )
            if not subjects or len(subjects) > 100 or any(len(s) > 128 for s in subjects):
                raise ValueError("所属学科须为1至100项，每项不超过128字")
            if not row["课程名称"] or len(row["课程名称"]) > 255:
                raise ValueError("课程名称须为1–255字")
            if row["来源"] not in {"B站", "bilibili", "Bilibili"}:
                raise ValueError("课程来源须为B站")
            from urllib.parse import urlparse

            parsed = urlparse(url)
            if (
                parsed.scheme not in {"http", "https"}
                or parsed.hostname not in {"www.bilibili.com", "bilibili.com"}
                or len(url) > 2048
            ):
                raise ValueError("播放链接须为完整B站链接")
            cover = row["封面"] or None
            if cover and (len(cover) > 2048 or not cover.startswith(("https://", "http://"))):
                raise ValueError("封面链接无效")
            duration = int(row["时长（分钟）"]) if row["时长（分钟）"] else None
            if duration is not None and not 0 <= duration <= 10000000:
                raise ValueError("时长须为非负整数分钟")
            explicit = row.get("视频总集数") or row.get("总集数")
            if explicit:
                episodes = int(explicit)
                if not 1 <= episodes <= 100000:
                    raise ValueError("视频总集数须为正整数")
                method = "Excel提供"
            else:
                if time.monotonic() - started > 90:
                    raise ValueError("在线核验超时，请补充分集数后重试")
                episodes = episode_lookup(url)
                method = "B站实时查询"
                time.sleep(0.2)
            record.update(
                subjects=subjects,
                new_subjects=[s for s in subjects if s not in names],
                url=url,
                cover=cover,
                duration=duration,
                episodes=episodes,
                episode_source=method,
                stage=row.get("阶段") or row["课程名称"],
                message="将以未上架状态导入",
            )
            if len(record["stage"]) > 128:
                record["stage"] = (
                    record["stage"][:117] + "-" + hashlib.sha256(url.encode()).hexdigest()[:10]
                )
        except ValueError as exc:
            record.update(
                state="invalid",
                message=str(exc)
                if not isinstance(exc, json.JSONDecodeError)
                else "B站返回格式无效，请补充视频总集数",
            )
        except (TypeError, OSError, TimeoutError, KeyError):
            record.update(
                state="invalid", message="字段无效或B站核验失败，请检查学科、链接、整数时长和总集数"
            )
        result.append(record)
    return result


def save_preview(actor_id, rows):
    with LOCK:
        now = time.monotonic()
        for token in list(CACHE):
            if CACHE[token]["until"] < now:
                del CACHE[token]
        if len(CACHE) >= 30:
            raise AppError(429, "RATE_LIMITED", "待处理预览过多，请稍后重试")
        token = secrets.token_urlsafe(32)
        CACHE[token] = {"owner": actor_id, "until": now + 1800, "rows": rows}
    return token


def confirm(engine, actor, context, token):
    with LOCK:
        preview = CACHE.get(token)
        if (
            not preview
            or preview["owner"] != actor["admin_user_id"]
            or preview["until"] < time.monotonic()
        ):
            raise AppError(409, "IMPORT_EXPIRED", "预览已过期、已确认或不属于当前账号，请重新上传")
        del CACHE[token]
    created = 0
    skipped = 0
    now = utc_now()
    with CourseService(engine).writing(actor, "course:create") as db:
        for row in preview["rows"]:
            if row["state"] != "ready":
                continue
            if db.execute(
                select(m.course.c.id).where(
                    m.course.c.course_url == row["url"], m.course.c.deleted_at.is_(None)
                )
            ).first():
                skipped += 1
                continue
            subjects = []
            for name in row["subjects"]:
                sid = db.execute(
                    select(m.subject.c.id).where(
                        m.subject.c.name == name, m.subject.c.deleted_at.is_(None)
                    )
                ).scalar_one_or_none()
                if sid is None:
                    require(actor, "subject:create")
                    sid = db.execute(
                        insert(m.subject).values(
                            name=name,
                            icon="📚",
                            sort_order=(
                                db.execute(select(func.max(m.subject.c.sort_order))).scalar() or 0
                            )
                            + 1,
                            created_at=now,
                            updated_at=now,
                        )
                    ).inserted_primary_key[0]
                    audit(db, actor, "subject.create", f"Excel导入学科:{sid}", context)
                subjects.append(sid)
            stage_name = row["stage"]
            stage = (
                db.execute(
                    select(m.stage).where(
                        m.stage.c.subject_id == subjects[0],
                        m.stage.c.name == stage_name,
                        m.stage.c.deleted_at.is_(None),
                    )
                )
                .mappings()
                .first()
            )
            if (
                stage
                and db.execute(
                    select(m.course.c.id).where(
                        m.course.c.stage_id == stage["id"],
                        m.course.c.deleted_at.is_(None),
                        m.course.c.course_url != row["url"],
                    )
                ).first()
            ):
                stage_name = (
                    stage_name[:117] + "-" + hashlib.sha256(row["url"].encode()).hexdigest()[:10]
                )
                stage = (
                    db.execute(
                        select(m.stage).where(
                            m.stage.c.subject_id == subjects[0],
                            m.stage.c.name == stage_name,
                            m.stage.c.deleted_at.is_(None),
                        )
                    )
                    .mappings()
                    .first()
                )
            if not stage:
                require(actor, "subject:create")
                stage_id = db.execute(
                    insert(m.stage).values(
                        subject_id=subjects[0],
                        name=stage_name,
                        sort_order=(
                            db.execute(
                                select(func.max(m.stage.c.sort_order)).where(
                                    m.stage.c.subject_id == subjects[0]
                                )
                            ).scalar()
                            or 0
                        )
                        + 1,
                        icon="📖",
                        created_at=now,
                        updated_at=now,
                    )
                ).inserted_primary_key[0]
                audit(db, actor, "stage.create", f"Excel导入阶段:{stage_id}", context)
            else:
                stage_id = stage["id"]
            cid = db.execute(
                insert(m.course).values(
                    stage_id=stage_id,
                    title=row["title"],
                    course_url=row["url"],
                    total_episodes=row["episodes"],
                    status="unpublished",
                    duration_minutes=row["duration"],
                    cover_url=row["cover"],
                    description="Excel导入；原表行号:"
                    + str(row["row"])
                    + "；分集来源:"
                    + row["episode_source"],
                    created_at=now,
                    updated_at=now,
                )
            ).inserted_primary_key[0]
            for sid in subjects[1:]:
                db.execute(
                    insert(m.course_subject_link).values(
                        course_id=cid, subject_id=sid, created_at=now
                    )
                )
            created += 1
            audit(db, actor, "course.create", f"Excel导入课程:{cid}", context)
        audit(db, actor, "course.import", f"新增{created};并发重复跳过{skipped}", context)
    return {
        "created_count": created,
        "duplicate_count": skipped,
        "invalid_count": sum(r["state"] == "invalid" for r in preview["rows"]),
    }
