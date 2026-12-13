from datetime import timezone
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Path, Query, Request
from pydantic import (
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    StrictBool,
    StringConstraints,
    field_validator,
)

from app.common.errors import AppError
from app.common.responses import respond
from app.modules.admin_auth.router import context
from app.modules.routes.service import RouteService
from app.modules.system.router import guard

router = APIRouter(prefix="/api/v1/admin", tags=["学习路线"])
RouteId = Annotated[int, Path(gt=0, le=2**63 - 1)]
InputId = Annotated[int, Field(strict=True, gt=0, le=2**63 - 1)]
Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=128)]
Description = Annotated[str, StringConstraints(strip_whitespace=True, max_length=1000)]
ProfileText = Annotated[str, StringConstraints(strip_whitespace=True, max_length=255)]


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid")


class RouteProfile(Input):
    target_audience: ProfileText | None = None
    education_requirement: ProfileText | None = None

    @field_validator("target_audience", "education_requirement")
    @classmethod
    def blank_as_null(cls, value: str | None) -> str | None:
        return value or None


class RouteInput(RouteProfile):
    subject_id: InputId
    name: Name
    description: Description | None = None
    is_enabled: StrictBool = True


class RouteEdit(RouteProfile):
    name: Name | None = None
    description: Description | None = None
    is_enabled: StrictBool | None = None
    expected_updated_at: AwareDatetime | None = None


class RouteCourse(Input):
    course_id: InputId
    sort_order: int = Field(strict=True, ge=1, le=2**31 - 1)


class RouteCourses(Input):
    courses: list[RouteCourse]
    expected_updated_at: AwareDatetime | None = None


def service(request):
    return RouteService(request.app.state.connections.engine)


def utc_stamp(value):
    return value.astimezone(timezone.utc).replace(tzinfo=None) if value is not None else None


@router.get("/routes")
def listing(
    request: Request,
    subject_id: int | None = Query(None, gt=0, le=2**63 - 1),
    keyword: str = Query("", max_length=128),
    is_enabled: bool | None = None,
    deleted: bool = False,
    page: int = Query(1, ge=1, le=2**31 - 1),
    page_size: int = Query(20, ge=1, le=100),
    actor=Depends(guard("route:view")),
):
    return respond(
        request,
        service(request).listing(subject_id, keyword.strip(), is_enabled, deleted, page, page_size),
    )


@router.get("/route-options")
def route_options(request: Request, actor=Depends(guard("route:view"))):
    return respond(request, {"subjects": service(request).subject_options()})


@router.get("/route-course-options")
def course_options(
    request: Request,
    subject_id: int = Query(gt=0, le=2**63 - 1),
    scope: Literal["subject", "other"] = "subject",
    keyword: str = Query("", max_length=255),
    page: int = Query(1, ge=1, le=2**31 - 1),
    page_size: int = Query(20, ge=1, le=100),
    actor=Depends(guard("route:view")),
):
    return respond(
        request,
        service(request).course_options(subject_id, scope, keyword.strip(), page, page_size),
    )


@router.post("/routes")
def create(body: RouteInput, request: Request, actor=Depends(guard("route:create"))):
    return respond(
        request, service(request).create(body.model_dump(), actor, context(request)), status=201
    )


@router.patch("/routes/{route_id}")
def edit(route_id: RouteId, body: RouteEdit, request: Request, actor=Depends(guard("route:edit"))):
    values = body.model_dump(exclude_unset=True, exclude={"expected_updated_at"})
    if not values or any(
        field in values and values[field] is None for field in ("name", "is_enabled")
    ):
        raise AppError(400, "VALIDATION_ERROR", "请填写需要修改的字段，名称和状态不可为空")
    return respond(
        request,
        service(request).edit(
            route_id, values, utc_stamp(body.expected_updated_at), actor, context(request)
        ),
    )


@router.delete("/routes/{route_id}")
def remove(route_id: RouteId, request: Request, actor=Depends(guard("route:delete"))):
    service(request).remove(route_id, actor, context(request))
    return respond(request)


@router.post("/routes/{route_id}/restorations")
def restore(route_id: RouteId, body: Input, request: Request, actor=Depends(guard("route:delete"))):
    return respond(request, service(request).restore(route_id, actor, context(request)))


@router.get("/routes/{route_id}/courses")
def ordered_courses(route_id: RouteId, request: Request, actor=Depends(guard("route:view"))):
    return respond(request, service(request).ordered_courses(route_id))


@router.put("/routes/{route_id}/courses")
def replace_courses(
    route_id: RouteId, body: RouteCourses, request: Request, actor=Depends(guard("route:edit"))
):
    ordered = sorted((row.model_dump() for row in body.courses), key=lambda row: row["sort_order"])
    if any(
        len({row[field] for row in ordered}) != len(ordered)
        for field in ("course_id", "sort_order")
    ):
        raise AppError(400, "VALIDATION_ERROR", "课程和排序号均不可重复")
    return respond(
        request,
        service(request).replace(
            route_id, ordered, utc_stamp(body.expected_updated_at), actor, context(request)
        ),
    )
