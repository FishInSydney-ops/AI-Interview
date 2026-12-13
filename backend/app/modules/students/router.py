from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Path, Query, Request, Response
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy.exc import DBAPIError

from app.common.errors import AppError
from app.common.responses import respond
from app.modules.admin_auth.router import context
from app.modules.students.service import StudentService
from app.modules.system.router import guard

router = APIRouter(prefix="/api/v1/admin", tags=["学员管理"])
StudentId = Annotated[int, Path(gt=0, le=2**63 - 1)]
Identifier = Annotated[int, Field(strict=True, gt=0, le=2**63 - 1)]
viewer = guard("student:view")


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class Batch(Input):
    ids: list[Identifier] = Field(min_length=1, max_length=100)
    action: Literal["enable", "disable", "delete"]

    @field_validator("ids")
    @classmethod
    def distinct(cls, ids):
        if len(ids) != len(set(ids)):
            raise ValueError("学员 ID 不可重复")
        return ids


class Export(Input):
    keyword: str = Field("", max_length=128)
    enabled: Literal[0, 1] | None = None


def service(request: Request, actor=Depends(viewer)):
    try:
        yield StudentService(request.app.state.connections.engine)
    except DBAPIError as exc:
        # Only translate the missing columns introduced by this module.
        if (
            exc.orig.args
            and exc.orig.args[0] == 1054
            and any(
                name in str(exc.orig)
                for name in ("student.enabled", "student.phone", "student.email")
            )
        ):
            raise AppError(
                503,
                "STUDENT_SCHEMA_PENDING",
                "学员管理需要数据库迁移 0007，请联系维护人员备份并升级数据库。",
            ) from None
        raise


Service = Annotated[StudentService, Depends(service)]


@router.get("/students")
def listing(
    request: Request,
    svc: Service,
    keyword: str = Query("", max_length=128),
    enabled: int | None = Query(None, ge=0, le=1),
    page: int = Query(1, ge=1, le=2**31 - 1),
    page_size: int = Query(20, ge=1, le=100),
):
    return respond(request, svc.listing(keyword.strip(), enabled, page, page_size))


@router.get("/students/{student_id}")
def detail(request: Request, student_id: StudentId, svc: Service):
    return respond(request, svc.detail(student_id))


@router.post("/student-batches")
def batch(request: Request, body: Batch, svc: Service, actor=Depends(viewer)):
    return respond(request, svc.batch(actor, context(request), body.ids, body.action))


@router.post("/student-exports")
def export_csv(request: Request, body: Export, svc: Service, actor=Depends(viewer)):
    csv = svc.export(actor, context(request), body.keyword, body.enabled)
    return Response(
        csv,
        media_type="text/csv",
        headers={"Content-Disposition": 'attachment; filename="students.csv"'},
    )


@router.post("/students/{student_id}/temporary-passwords")
def temporary_password(
    request: Request, student_id: StudentId, body: Input, svc: Service, actor=Depends(viewer)
):
    result = svc.temporary_password(actor, context(request), student_id)
    return respond(request, result, status=201)
