import hashlib
import json
import secrets
import subprocess
import sys
import threading
import time
from dataclasses import dataclass
from pathlib import Path

from sqlalchemy import insert

from app.common.errors import AppError
from app.infrastructure.models import interview_question as bank
from app.infrastructure.models import subject
from app.modules.admin_auth.security import utc_now
from app.modules.interviews.service import InterviewService, draft, duplicates
from app.modules.subjects.service import get
from app.modules.system.service import audit

MAX_BYTES = 20 * 1024 * 1024
TTL = 1800
workers = threading.BoundedSemaphore(2)
lock = threading.Lock()


@dataclass
class Preview:
    owner: int
    expires: float
    subject_id: int
    filename: str
    file_hash: str
    pages: dict[int, int]


cache: dict[str, Preview] = {}


def parse_pdf(content):
    if not content.startswith(b"%PDF-"):
        raise AppError(400, "INVALID_PDF", "请选择有效的 PDF 文件")
    if not workers.acquire(blocking=False):
        raise AppError(429, "RATE_LIMITED", "正在解析其他 PDF，请稍后重试")
    try:
        process = subprocess.run(
            [sys.executable, "-I", str(Path(__file__).with_name("pdf_reader.py"))],
            input=content,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            timeout=45,
            check=True,
        )
        result = json.loads(process.stdout)
    except (subprocess.SubprocessError, ValueError):
        raise AppError(400, "INVALID_PDF", "PDF 损坏或解析超时，请检查或拆分文件") from None
    finally:
        workers.release()
    if "error" in result:
        raise AppError(400, "INVALID_PDF", result["error"])
    return result["rows"]


def preview(engine, owner, subject_id, filename, content):
    rows = parse_pdf(content)
    file_hash = hashlib.sha256(content).hexdigest()
    for seq, row in enumerate(rows, 1):
        row["seq"] = seq
    with engine.begin() as db:
        get(db, subject, subject_id, False)
        duplicates(db, subject_id, rows, file_hash)
    for row in rows:
        del row["content_hash"]
    token = secrets.token_urlsafe(32)
    now = time.monotonic()
    with lock:
        for key in list(cache):
            if cache[key].expires <= now:
                del cache[key]
        if len(cache) >= 64:
            raise AppError(429, "RATE_LIMITED", "待确认文件过多，请稍后重试")
        cache[token] = Preview(
            owner,
            now + TTL,
            subject_id,
            filename,
            file_hash,
            {row["seq"]: row["page"] for row in rows},
        )
    return dict(preview_token=token, expires_in=TTL, rows=rows)


def confirm(engine, actor, context, body):
    # Keep only immutable source coordinates on the server. Allow partial submissions.
    rows = [row.model_dump() for row in body.rows]
    with lock:
        entry = cache.get(body.preview_token)
        if (
            not entry
            or entry.owner != actor["admin_user_id"]
            or entry.expires <= time.monotonic()
            or any(row["seq"] not in entry.pages for row in rows)
        ):
            raise AppError(409, "IMPORT_EXPIRED", "预览已过期、已提交或无效，请重新预览")
        pages = {row["seq"]: entry.pages.pop(row["seq"]) for row in rows}
    try:
        with InterviewService(engine).writing(actor, "kb:upload") as db:
            return apply_rows(db, entry, body, rows, pages, actor, context)
    except Exception:
        with lock:
            entry.pages.update(pages)
        raise


def apply_rows(db, entry, body, rows, pages, actor, context):
    get(db, subject, entry.subject_id, False)
    duplicates(db, entry.subject_id, rows, entry.file_hash)
    now = utc_now()
    values = [
        dict(
            draft(row, entry.subject_id, body, now),
            source_file=entry.filename,
            source_page=pages[row["seq"]],
            source_seq=row["seq"],
            source_hash=entry.file_hash,
        )
        for row in rows
        if not row["duplicate"]
    ]
    if values:
        db.execute(insert(bank), values)
    skipped = len(rows) - len(values)
    audit(
        db,
        actor,
        "kb.import",
        f"方向:{entry.subject_id} 新增{len(values)} 跳过{skipped} {entry.filename}",
        context,
    )
    return dict(created_count=len(values), duplicate_count=skipped)
