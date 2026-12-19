import re
from datetime import datetime, timezone
from typing import Literal

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.common.errors import AppError
from app.common.responses import respond
from app.common.schemas import ApiResponse
from app.modules.admin_auth.security import utc_now
from app.modules.portal.auth_service import StudentAuthService

COOKIE_PATH = "/api/v1/portal"


def check_origin(request: Request):
    if request.method not in {"GET", "HEAD"} and (
        request.headers.get("origin") not in request.app.state.settings.student_allowed_origins
        or request.headers.get("x-requested-with") != "XMLHttpRequest"
    ):
        raise AppError(403, "FORBIDDEN", "请求来源无效，请从学员端页面重试")


router = APIRouter(
    prefix=COOKIE_PATH, tags=["学员认证与个人信息"], dependencies=[Depends(check_origin)]
)


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Credentials(Input):
    username: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=1, max_length=128)

    @field_validator("username", mode="before")
    @classmethod
    def trim(cls, value):
        return value.strip() if isinstance(value, str) else value


class Registration(Credentials):
    username: str = Field(pattern=r"^[A-Za-z0-9_\-\u4e00-\u9fff]{1,64}$")
    password: str = Field(min_length=8, max_length=128, pattern=r"\S")


class PasswordChange(Input):
    new_password: str = Field(min_length=8, max_length=128, pattern=r"\S")
    current_password: str | None = Field(None, max_length=128)


class ProfileChanges(Input):
    model_config = ConfigDict(str_strip_whitespace=True)
    nickname: str | None = Field(None, max_length=128, pattern=r"^[^\p{Cc}]*$")
    phone: str | None = Field(None, max_length=32, pattern=r"^$|^\+?[0-9]([ -]?[0-9]){5,14}$")
    email: str | None = Field(None, max_length=254, pattern=r"^$|^[^\s@]+@[^\s@.]+(\.[^\s@.]+)+$")

    @field_validator("nickname", "phone", "email")
    @classmethod
    def optional_value(cls, value):
        if value and re.search(r"[\x00-\x1f\x7f]", value):
            raise ValueError("不能包含控制字符")
        return value or None


class Registered(BaseModel):
    id: int
    username: str


class Profile(Registered):
    nickname: str | None
    phone: str | None
    email: str | None
    created_at: datetime
    avatar_path: str | None
    onboarding_completed: bool


class Session(BaseModel):
    purpose: Literal["normal", "password_reset"]
    expires_at: datetime


def service(request):
    return StudentAuthService(request.app.state.connections.engine)


def cookie(request):
    return request.cookies.get(request.app.state.settings.student_cookie_name)


def peer(request):
    return request.client.host if request.client else "unknown"


def cookie_options(request):
    return dict(
        key=request.app.state.settings.student_cookie_name,
        path=COOKIE_PATH,
        secure=request.app.state.settings.student_cookie_secure,
        httponly=True,
        samesite="strict",
    )


def authenticated(request, token, session, *, include_session=True):
    response = respond(request, session if include_session else None)
    expires = session["expires_at"]
    response.set_cookie(
        **cookie_options(request),
        value=token,
        max_age=max(0, int((expires - utc_now()).total_seconds())),
        expires=expires.replace(tzinfo=timezone.utc),
    )
    return response


@router.post("/auth/registrations", status_code=201, response_model=ApiResponse[Registered])
def register(request: Request, body: Registration):
    result = service(request).register(body.username, body.password, peer(request))
    return respond(request, result, status=201)


@router.post("/auth/sessions", response_model=ApiResponse[Session])
def login(request: Request, body: Credentials):
    result = service(request).login(body.username, body.password, cookie(request), peer(request))
    return authenticated(request, *result)


@router.get("/auth/session", response_model=ApiResponse[Session])
def session(request: Request):
    return respond(request, service(request).session(cookie(request)))


@router.delete("/auth/session", response_model=ApiResponse[None])
def logout(request: Request):
    service(request).logout(cookie(request))
    response = respond(request)
    response.delete_cookie(**cookie_options(request))
    return response


@router.post("/auth/password", response_model=ApiResponse[None])
def password(request: Request, body: PasswordChange):
    result = service(request).change_password(
        cookie(request), body.new_password, body.current_password, peer(request)
    )
    return authenticated(request, *result, include_session=False)


@router.get("/me", response_model=ApiResponse[Profile])
def profile(request: Request):
    return respond(request, service(request).profile(cookie(request)))


@router.patch("/me", response_model=ApiResponse[Profile])
def edit_profile(request: Request, body: ProfileChanges):
    if not body.model_fields_set:
        raise AppError(400, "VALIDATION_ERROR", "请至少提交一项个人信息")
    changes = body.model_dump(exclude_unset=True)
    return respond(request, service(request).profile(cookie(request), changes))
