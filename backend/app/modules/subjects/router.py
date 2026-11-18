from datetime import datetime, timezone

from fastapi import APIRouter, Depends, Path, Query, Request
from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.common.responses import respond
from app.modules.admin_auth.router import context
from app.modules.subjects.service import SubjectService
from app.modules.system.router import guard

router = APIRouter(prefix="/api/v1/admin", tags=["学科与阶段"])


class Fields(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str | None = Field(default=None, min_length=1, max_length=128)
    icon: str | None = Field(default=None, max_length=32)
    description: str | None = Field(default=None, max_length=1000)
    theme_color: str | None = Field(default=None, pattern=r"^#[0-9a-fA-F]{6}$")
    sort_order: int | None = Field(default=None, ge=0, le=999999)
    is_enabled: bool | None = None
    subject_id: int | None = Field(default=None, gt=0)
    expected_updated_at: datetime | None = None

    @model_validator(mode="after")
    def validate_name(self):
        if self.name is not None:
            self.name = self.name.strip()
            if not self.name:
                raise ValueError("名称不能为空")
        return self


def service(request):
    return SubjectService(request.app.state.connections.engine)


class MoveInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    direction: str = Field(pattern=r"^(up|down)$")


def register(kind, path):
    @router.post("/" + path + "/{entity_id}/position", name="move_" + path)
    def move(
        body: MoveInput,
        request: Request,
        entity_id: int = Path(gt=0),
        actor=Depends(guard("subject:edit")),
    ):
        service(request).move(kind, entity_id, body.direction, actor, context(request))
        return respond(request)

    @router.get("/" + path, name="list_" + path)
    def listing(
        request: Request,
        deleted: bool = False,
        page: int = Query(1, ge=1),
        page_size: int = Query(20, ge=1, le=100),
        subject_id: int | None = Query(None, gt=0),
        keyword: str = Query("", max_length=128),
        actor=Depends(guard("subject:view")),
    ):
        return respond(
            request, service(request).listing(kind, deleted, page, page_size, subject_id, keyword)
        )

    def payload(body, create):
        from app.common.errors import AppError

        values = body.model_dump(exclude_unset=True)
        allowed = {"name", "icon", "sort_order", "expected_updated_at"} | (
            {"description", "theme_color"} if kind == "subject" else {"is_enabled"}
        )
        if create and kind == "stage":
            allowed.add("subject_id")
        if set(values) - allowed or not values:
            raise AppError(400, "VALIDATION_ERROR", "包含不允许的字段或没有修改内容")
        if create and (not values.get("name") or kind == "stage" and not values.get("subject_id")):
            raise AppError(400, "VALIDATION_ERROR", "名称及阶段归属为必填项")
        for key in ["name", "sort_order", "is_enabled", "theme_color", "subject_id"]:
            if key in values and values[key] is None:
                raise AppError(400, "VALIDATION_ERROR", f"{key}不能为空")
        stamp = values.pop("expected_updated_at", None)
        if not values:
            raise AppError(400, "VALIDATION_ERROR", "至少提供一个内容修改字段")
        if create and stamp:
            raise AppError(400, "VALIDATION_ERROR", "创建时无需提供修改时间")
        if stamp:
            if stamp.tzinfo is None:
                raise AppError(400, "VALIDATION_ERROR", "修改时间必须包含时区")
            values["expected_updated_at"] = stamp.astimezone(timezone.utc).replace(tzinfo=None)
        return values

    @router.post("/" + path, name="create_" + path)
    def create(body: Fields, request: Request, actor=Depends(guard("subject:create"))):
        return respond(
            request,
            service(request).save(kind, actor, context(request), payload(body, True)),
            status=201,
        )

    @router.patch("/" + path + "/{entity_id}", name="update_" + path)
    def edit(
        body: Fields,
        request: Request,
        entity_id: int = Path(gt=0),
        actor=Depends(guard("subject:edit")),
    ):
        return respond(
            request,
            service(request).save(kind, actor, context(request), payload(body, False), entity_id),
        )

    @router.get("/" + path + "/{entity_id}/deletion-impact", name="impact_" + path)
    def impact(
        request: Request, entity_id: int = Path(gt=0), actor=Depends(guard("subject:delete"))
    ):
        return respond(request, service(request).impact(kind, entity_id))

    @router.delete("/" + path + "/{entity_id}", name="delete_" + path)
    def remove(
        request: Request, entity_id: int = Path(gt=0), actor=Depends(guard("subject:delete"))
    ):
        return respond(request, service(request).delete(kind, entity_id, actor, context(request)))

    @router.post("/" + path + "/{entity_id}/restorations", name="restore_" + path)
    def restore(
        request: Request, entity_id: int = Path(gt=0), actor=Depends(guard("subject:delete"))
    ):
        return respond(request, service(request).restore(kind, entity_id, actor, context(request)))


register("subject", "subjects")
register("stage", "stages")


@router.post("/deletion-batches/{batch_id}/restorations")
def restore_batch(
    request: Request, batch_id: int = Path(gt=0), actor=Depends(guard("subject:delete"))
):
    return respond(request, service(request).restore_batch(batch_id, actor, context(request)))
