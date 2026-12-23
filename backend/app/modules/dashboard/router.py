"""Admin dashboard HTTP routes."""

from fastapi import APIRouter, Depends, Query, Request

from app.common.errors import AppError
from app.common.responses import respond
from app.modules.dashboard.service import DashboardService
from app.modules.system.router import guard

router = APIRouter(prefix="/api/v1/admin", tags=["数据看板"])
ALLOWED_DAYS = (7, 30, 90)


@router.get("/dashboard")
def overview(
    request: Request,
    days: int = Query(7),
    actor=Depends(guard("dashboard:view")),
):
    if days not in ALLOWED_DAYS:
        raise AppError(400, "VALIDATION_ERROR", "时间范围仅支持 7、30 或 90 天")
    service = DashboardService(request.app.state.connections.engine)
    return respond(request, service.overview(actor, days=days))
